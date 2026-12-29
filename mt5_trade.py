"""Bot ke naye signal XM DEMO par lagata hai. Margin $20-25 wala lot."""
import json
import math
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta

MIN_MARGIN, MAX_MARGIN = 20.0, 25.0
MAX_AGE = 20 * 60  # isse purana signal = late entry, nahi lagana
TICK_WAIT = 30  # XM se price aane ka intezaar (second)
NAMES = {"GOLD (futures)": "GOLD", "EURUSD": "EURUSD", "GBPUSD": "GBPUSD",
         "GBPJPY": "GBPJPY", "USDJPY": "USDJPY", "BTCUSD": "BTCUSD", "ETHUSD": "ETHUSD"}


def fresh_signals(state, now):
    return [t for t in state.get("_v9_trades", [])
            if not t.get("out") and not t.get("pending") and t.get("name") in NAMES
            and 0 <= now - t["ts"] <= MAX_AGE]


def symbol_pattern(name):
    return re.compile("^" + NAMES[name] + r"(\.i)?#?$")


def find_symbol(mt5, name):
    pattern = symbol_pattern(name)
    for s in mt5.symbols_get() or []:
        if pattern.match(s.name) and s.trade_mode == mt5.SYMBOL_TRADE_MODE_FULL:
            mt5.symbol_select(s.name, True)
            return mt5.symbol_info(s.name)
    return None


def get_tick(mt5, symbol):
    """Symbol select karne ke turant baad price khali aa sakta hai, isliye thoda rukte hain."""
    for _ in range(TICK_WAIT):
        tick = mt5.symbol_info_tick(symbol)
        if tick is not None and tick.ask > 0 and tick.bid > 0:
            return tick
        time.sleep(1)
    return None


def pick_lot(per_lot, step, vmin, vmax):
    """Sabse chhota lot jiska margin $20 se kam na ho aur $25 se zyada na ho."""
    if not per_lot or per_lot <= 0:
        return None
    lot = max(vmin, math.ceil(MIN_MARGIN / per_lot / step - 1e-9) * step)
    lot = round(lot, 2)
    if lot > vmax or lot * per_lot > MAX_MARGIN:
        return None
    return lot


def already_done(mt5, tag):
    start = datetime.now() - timedelta(days=7)
    end = datetime.now() + timedelta(days=2)
    for items in (mt5.positions_get(), mt5.orders_get(),
                  mt5.history_orders_get(start, end)):
        if items is None:
            raise RuntimeError("purane order padh nahi paye")
        if any(i.comment == tag for i in items):
            return True
    return False


def symbol_busy(mt5, name):
    """Is pair pe koi bhi khula trade/order ho (haath se lagaya hua bhi) to True."""
    pattern = symbol_pattern(name)
    for items in (mt5.positions_get(), mt5.orders_get()):
        if items is None:
            raise RuntimeError("khule trade padh nahi paye")
        if any(pattern.match(i.symbol) for i in items):
            return True
    return False


def place(mt5, sig):
    name, side = sig["name"], sig["sig"]
    tag = f"sig{sig['id']}-{int(sig['ts'])}"
    if already_done(mt5, tag):
        print(name, "pehle hi lag chuka, skip")
        return True
    if symbol_busy(mt5, name):
        print(name, "pe pehle se trade khula hai, dusra nahi lagaya")
        return True
    info = find_symbol(mt5, name)
    if info is None:
        print("SKIP", name, "XM symbol nahi mila")
        return False
    tick = get_tick(mt5, info.name)
    if tick is None:
        print("SKIP", name, "price nahi mila")
        return False
    buy = side == "BUY"
    price = tick.ask if buy else tick.bid
    kind = mt5.ORDER_TYPE_BUY if buy else mt5.ORDER_TYPE_SELL
    # Bot aur XM ke price thode alag hote hain (Gold futures), isliye SL/TP ki doori same rakhi hai
    sl_dist, tp_dist = abs(sig["entry"] - sig["sl"]), abs(sig["tp"] - sig["entry"])
    moved = (price - sig["entry"]) * (1 if buy else -1)
    if name != "GOLD (futures)" and abs(moved) > 0.3 * sl_dist:
        print("SKIP", name, "price entry se door nikal gaya")
        return False
    lot = pick_lot(mt5.order_calc_margin(kind, info.name, 1.0, price),
                   info.volume_step, info.volume_min, info.volume_max)
    if lot is None:
        print("SKIP", name, "$20-25 margin wala lot nahi banta")
        return False
    sign = 1 if buy else -1
    request = {"action": mt5.TRADE_ACTION_DEAL, "symbol": info.name, "volume": lot,
               "type": kind, "price": price,
               "sl": round(price - sign * sl_dist, info.digits),
               "tp": round(price + sign * tp_dist, info.digits),
               "deviation": 50, "magic": 909090, "comment": tag,
               "type_filling": mt5.ORDER_FILLING_FOK if info.filling_mode & 1
               else mt5.ORDER_FILLING_IOC if info.filling_mode & 2 else mt5.ORDER_FILLING_RETURN}
    result = mt5.order_send(request)
    if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
        print("FAIL", name, getattr(result, "retcode", None), getattr(result, "comment", mt5.last_error()))
        return False
    print("ORDER LAG GAYA", info.name, side, "lot", lot, "SL", request["sl"], "TP", request["tp"])
    return True


def main():
    with open("state.json", encoding="utf-8") as f:
        signals = fresh_signals(json.load(f), time.time())
    if not signals:
        print("Koi naya signal nahi, XM login bhi nahi kiya")
        return 0

    import MetaTrader5 as mt5
    from mt5_login_test import install_xm

    login = int(os.environ["MT5_LOGIN"].strip())
    password = os.environ["MT5_PASSWORD"]
    server = os.environ["MT5_SERVER"].strip()
    terminal = install_xm()
    if not terminal:
        return 1
    config = os.path.abspath("start.ini")
    with open(config, "w", encoding="utf-16") as f:
        f.write(f"[Common]\nLogin={login}\nPassword={password}\nServer={server}\n"
                "[Experts]\nAllowLiveTrading=1\nEnabled=1\n")
    subprocess.Popen([terminal, "/config:" + config])
    time.sleep(60)
    try:
        if not mt5.initialize(terminal, login=login, password=password, server=server, timeout=60000):
            print("FAIL login", mt5.last_error())
            return 1
        account = mt5.account_info()
        if account is None or account.trade_mode != mt5.ACCOUNT_TRADE_MODE_DEMO:
            print("STOP: demo account nahi hai")
            return 1
        ok = [place(mt5, s) for s in signals]
        return 0 if all(ok) else 1
    finally:
        mt5.shutdown()
        if os.path.exists(config):
            os.remove(config)


if __name__ == "__main__":
    sys.exit(main())

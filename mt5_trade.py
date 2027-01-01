"""Bot ke naye signal XM DEMO par lagata hai. Margin $20-25 wala lot."""
import json
import math
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta

MIN_MARGIN, MAX_MARGIN = 20.0, 25.0
MAX_AGE = 2 * 3600
ARM_WINDOW = 30 * 60  # LIMIT signal aane ke itni der tak XM pe limit order lagane jao
NEAR = 0.3  # entry se SL doori ka 30% tak = abhi market order
LIMIT_LIFE = 24 * 3600
CANCEL_WINDOW = 30 * 60  # signal band hone ke itni der tak pending order cancel karne jao
TICK_WAIT = 30  # XM se price aane ka intezaar (second)
NAMES = {"GOLD (futures)": "GOLD", "EURUSD": "EURUSD", "GBPUSD": "GBPUSD",
         "GBPJPY": "GBPJPY", "USDJPY": "USDJPY", "BTCUSD": "BTCUSD", "ETHUSD": "ETHUSD"}
# Setup B (demo test): XM pe NAYE auto order sirf inke. Telegram signal sab pair ke pehle jaise.
AUTO_PAIRS = ("GOLD (futures)", "GBPJPY")


def is_new(t, now):
    """Order lagane layak signal: seedha/fill ho chuka, ya LIMIT signal jo abhi-abhi Telegram pe gaya."""
    if t.get("out"):
        return False
    if t.get("pending"):
        return bool(t.get("armed")) and 0 <= now - t.get("armed_ts", 0) <= ARM_WINDOW
    return 0 <= now - t["ts"] <= MAX_AGE


def fresh_signals(state, now):
    """Naye signal (order lagana) + abhi-abhi band hue signal (bacha pending order cancel karna)."""
    mine = [t for t in state.get("_v9_trades", []) if t.get("name") in NAMES]
    closed = [t for t in mine if t.get("out") and 0 <= now - t.get("closed_ts", 0) <= CANCEL_WINDOW]
    on_ts = state.get("_mgr_on_ts", 0)  # manager: "auto band" mein naye order nahi, purane signal baad mein bhi nahi
    new = [] if state.get("_mgr_auto_off") else [
        t for t in mine if t["name"] in AUTO_PAIRS and is_new(t, now) and t.get("armed_ts", t.get("ts", 0)) >= on_ts]
    return closed + new  # pehle cancel, phir naye


def tag_of(sig):
    """Order ki pehchaan. LIMIT signal ka ts fill pe badalta hai, isliye wahan armed_ts (jo nahi badalta)."""
    if sig.get("armed_ts"):
        return f"sig{sig['id']}-a{int(sig['armed_ts'])}"
    return f"sig{sig['id']}-{int(sig['ts'])}"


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


def yahoo_gold():
    """Gold futures (bot wala price) ki 1 minute candles: [(time, close)]."""
    url = "https://query1.finance.yahoo.com/v8/finance/chart/GC=F?interval=1m&range=1d"
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=30) as reply:
        res = json.load(reply)["chart"]["result"][0]
    closes = res["indicators"]["quote"][0]["close"]
    return [(t, c) for t, c in zip(res["timestamp"], closes) if c is not None][:-1]


def gold_gap(mt5, symbol, tick):
    """XM price minus bot price, dono ek hi minute ke. Na mile to None."""
    try:
        bot = yahoo_gold()
        shift = round((tick.time - time.time()) / 3600) * 3600  # XM server ka time zone
        rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M1, 0, 500)
        xm = {int(r["time"]) - shift: float(r["close"]) for r in rates}
        for t, c in reversed(bot):
            minute = t - t % 60
            if minute in xm and abs(xm[minute] - c) < 100:
                return xm[minute] - c
    except Exception as e:
        print("Gold price farak nahi nikla:", e)
    return None


def cancel(mt5, sig):
    """Bot ke hisaab se trade khatam (TP/SL), par XM pe limit order abhi tak pending: hata do."""
    tag = tag_of(sig)
    orders = mt5.orders_get()
    if orders is None:
        raise RuntimeError("pending order padh nahi paye")
    ok = True
    for order in orders:
        if order.comment != tag:
            continue
        result = mt5.order_send({"action": mt5.TRADE_ACTION_REMOVE, "order": order.ticket})
        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            print("FAIL cancel", sig["name"], getattr(result, "retcode", None))
            ok = False
        else:
            print("PENDING ORDER CANCEL", sig["name"], sig["out"])
    return ok


def place(mt5, sig):
    name, side = sig["name"], sig["sig"]
    tag = tag_of(sig)
    pending = bool(sig.get("pending"))  # LIMIT signal: price abhi entry tak nahi aaya
    if already_done(mt5, tag):
        print(name, "pehle hi lag chuka, skip")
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
    # Gold: bot (futures) aur XM ke price ka farak jodte hain
    gap = gold_gap(mt5, info.name, tick) if name == "GOLD (futures)" else 0.0
    if gap is None and pending:  # farak bina sahi limit level pata nahi, market order entry se pehle lag jata
        print("SKIP", name, "Gold ka price farak nahi mila")
        return False
    sl_dist, tp_dist = abs(sig["entry"] - sig["sl"]), abs(sig["tp"] - sig["entry"])
    entry = price if gap is None else sig["entry"] + gap  # farak na mile to pehle jaisa market order
    sign = 1 if buy else -1
    moved = (price - entry) * sign  # + matlab price TP ki taraf (entry se door)
    if moved >= tp_dist or moved <= -sl_dist:
        print("SKIP", name, "price TP/SL tak pahunch chuka")
        return True
    # LIMIT signal: entry se pehle kabhi market order nahi (broker ki kam se kam doori chhod ke)
    limit = moved > (info.trade_stops_level * info.point if pending else NEAR * sl_dist)
    # entry se behtar price mil raha ho to SL/TP asli level par hi
    base = entry if limit or moved < 0 else price
    if limit:
        price = round(entry, info.digits)
        kind = mt5.ORDER_TYPE_BUY_LIMIT if buy else mt5.ORDER_TYPE_SELL_LIMIT
    lot = pick_lot(mt5.order_calc_margin(mt5.ORDER_TYPE_BUY if buy else mt5.ORDER_TYPE_SELL,
                                         info.name, 1.0, price),
                   info.volume_step, info.volume_min, info.volume_max)
    if lot is None:
        print("SKIP", name, "$20-25 margin wala lot nahi banta")
        return False
    request = {"action": mt5.TRADE_ACTION_PENDING if limit else mt5.TRADE_ACTION_DEAL,
               "symbol": info.name, "volume": lot, "type": kind, "price": price,
               "sl": round(base - sign * sl_dist, info.digits),
               "tp": round(base + sign * tp_dist, info.digits),
               "deviation": 50, "magic": 909090, "comment": tag,
               "type_filling": mt5.ORDER_FILLING_RETURN if limit
               else mt5.ORDER_FILLING_FOK if info.filling_mode & 1
               else mt5.ORDER_FILLING_IOC if info.filling_mode & 2 else mt5.ORDER_FILLING_RETURN}
    if limit:
        life = LIMIT_LIFE
        if pending:  # bot ka setup jab tak zinda, tabhi tak order
            life = max(600, int(sig["ts"] + sig.get("ttl", LIMIT_LIFE) - time.time()))
        request["type_time"] = mt5.ORDER_TIME_SPECIFIED
        request["expiration"] = int(tick.time) + life
    result = mt5.order_send(request)
    done = (mt5.TRADE_RETCODE_DONE, mt5.TRADE_RETCODE_PLACED)
    if result is None or result.retcode not in done:
        print("FAIL", name, getattr(result, "retcode", None), getattr(result, "comment", mt5.last_error()))
        return False
    print("LIMIT ORDER LAGA" if limit else "ORDER LAG GAYA", info.name, side, "lot", lot,
          "price", price, "SL", request["sl"], "TP", request["tp"])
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
        ok = [cancel(mt5, s) if s.get("out") else place(mt5, s) for s in signals]
        return 0 if all(ok) else 1
    finally:
        mt5.shutdown()
        if os.path.exists(config):
            os.remove(config)


if __name__ == "__main__":
    sys.exit(main())

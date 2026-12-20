"""Signal bot v16 = v14 + LIMIT signal sirf tab jab price ENTRY ke PAAS aaye (user ke kehne pe).

PROBLEM (screenshot): setup banta tha, signal turant aa jaata tha (price entry se door), phir price entry tak aata hi
nahi tha ya seedha TP chala jaata tha, to "LIMIT cancel" aata tha. Kabhi signal 24 ghante baad bhi aata tha.

v16 KYA KARTA HAI:
  1. Limit setup banta hai to Telegram pe KUCH nahi jaata. Bot usse chup-chaap "pending" rakhta hai.
  2. Har run mein (aur jab price paas ho to har 20 second) LIVE price dekhta hai (5 minute candle, abhi ki bhi).
     Price entry ke itne paas aa jaye ki ~4 x (5 min candle ATR) ke andar ho (setup TF ke 0.5 ATR se zyada door nahi)
     to ab signal bhejta hai: "SELL LIMIT / BUY LIMIT, Entry, SL, TP". Tab limit order laga do.
  3. Price signal bheje bina entry chhoo gaya, ya entry se pehle TP tak chala gaya, ya time khatam ho gaya
     to setup CHUP-CHAAP hata deta hai. Koi cancel message nahi, result mein nahi ginta.
  4. Signal bhejne ke BAAD ka update pehle jaisa: LIMIT fill, (fill se pehle TP / time khatam hone pe LIMIT cancel),
     SL / TP / BE.
  5. Live price: GitHub secret TWELVE_DATA_KEY ho to forex / BTC / ETH ka live price Twelve Data se, warna Yahoo.
Baaki sab v14 jaisa (saaf message, seekhna, journal). v16 load na ho to launcher v14 chala deta hai.
"""
import calendar
import json
import os
import time

import signal_bot_v9 as v9
import signal_bot_v12 as v12
import signal_bot_v14 as v14

NEAR_MULT = 4.0       # entry ke kitna paas signal: 4 x 5-minute candle ATR
NEAR_CAP_ATR = 0.5    # par setup TF ke 0.5 ATR se zyada door nahi
WATCH_MULT = 6.0      # itne ke andar price ho to run ke andar 20 sec pe dekhte rahenge
LOOP_SECS = 8 * 60    # ek run mein zyada se zyada itni der dekhna (cron 15 min ka hai)
LOOP_STEP = 20
BUCKET = 300          # 5 minute candle

_prev_send = v9.send  # v14 ka filter wala send


def _is_limit_signal(text):
    first = text.split("\n", 1)[0]
    return first.startswith(("\U0001F7E2", "\U0001F534")) and " LIMIT |" in first


def send(text):
    """Setup banne pe aane wala LIMIT signal rok do. Arm hone pe signal seedha _prev_send se jaata hai."""
    try:
        if _is_limit_signal(text):
            print("v16: LIMIT signal abhi nahi bheja (price entry se door):", text.split("\n", 1)[0][:60])
            return
    except Exception as e:
        print("v16 send filter error:", type(e).__name__, e)
    return _prev_send(text)


v9.send = send


# ------------------------------------------------------------------ live data
# Twelve Data (free key, secret TWELVE_DATA_KEY) sirf entry ke paas wale live price ke liye. Key na ho / error aaye
# to Yahoo (pehle jaisa). GOLD jaanbujhkar nahi: bot GC=F (futures) se setup banata hai, Twelve Data ka XAU/USD
# spot hai (price alag), isliye Gold ka live price bhi Yahoo GC=F se hi dekhte hain.
TD_SYMBOL = {"EURUSD": "EUR/USD", "GBPUSD": "GBP/USD", "GBPJPY": "GBP/JPY", "USDJPY": "USD/JPY",
             "BTCUSD": "BTC/USD", "ETHUSD": "ETH/USD"}


def _fetch_td(name, key):
    r = v9.requests.get(
        "https://api.twelvedata.com/time_series",
        params={"symbol": TD_SYMBOL[name], "interval": "5min", "outputsize": 300, "order": "ASC",
                "timezone": "UTC", "apikey": key},
        timeout=20,
    )
    r.raise_for_status()
    js = r.json()
    if js.get("status") == "error" or "values" not in js:
        raise RuntimeError(str(js.get("message", "twelvedata error"))[:80])
    rows = [
        (calendar.timegm(time.strptime(v["datetime"], "%Y-%m-%d %H:%M:%S")),
         float(v["open"]), float(v["high"]), float(v["low"]), float(v["close"]))
        for v in js["values"]
    ]
    rows.sort()
    return rows


def _fetch_yahoo(name):
    """5 minute candle (abhi ban rahi candle ke saath). [(ts, o, h, l, c)]"""
    ticker = v9.MARKETS[name]
    r = v9.requests.get(
        "https://query1.finance.yahoo.com/v8/finance/chart/" + ticker,
        params={"interval": "5m", "range": "5d"},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=20,
    )
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    return [
        (t, o, h, l, c)
        for t, o, h, l, c in zip(res["timestamp"], q["open"], q["high"], q["low"], q["close"])
        if None not in (o, h, l, c)
    ]


def _fetch_live(name):
    key = (os.environ.get("TWELVE_DATA_KEY") or "").strip()
    if key and name in TD_SYMBOL:
        try:
            rows = _fetch_td(name, key)
            if rows:
                return rows
        except Exception as e:  # limit / network: Yahoo pe wapas
            print("v16 twelvedata error, Yahoo use kar rahe:", name, type(e).__name__, str(e)[:80])
    return _fetch_yahoo(name)


def _atr(rows, n=14):
    trs = []
    for i in range(1, len(rows)):
        h, l, pc = rows[i][2], rows[i][3], rows[i - 1][4]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    last = trs[-n:]
    return sum(last) / len(last) if last else 0.0


def near_dist(t, rows):
    d = NEAR_MULT * _atr(rows[-60:])
    risk = abs(t["entry"] - t["sl"])
    ar = t.get("atr_ratio") or 0
    if ar > 0:
        d = min(d, NEAR_CAP_ATR * risk / ar)
    return d


# ---------------------------------------------------------------- pending logic
def process_pending(state, now, get_rows=None):
    """Return (changed, near_any). near_any = koi unarmed setup price ke kaafi paas hai (loop chalao)."""
    get_rows = get_rows or _fetch_live
    changed, near_any, cache = False, False, {}
    for t in v9.trades(state):
        if not t.get("pending") or t.get("out"):
            continue
        name = t["name"]
        if name not in cache:
            try:
                cache[name] = get_rows(name)
            except Exception as e:
                print("v16 live data error:", name, type(e).__name__, e)
                cache[name] = None
        rows = cache[name]
        if not rows:
            continue
        buy = t["sig"] == "BUY"
        p, tp = t["entry"], t["tp"]
        armed = bool(t.get("armed"))
        tag = f"{v14._pair(name)} {t['sig']} {t['short']}"
        start = (t["armed_ts"] if armed else t["ts"]) - BUCKET

        fill_ts, tp_first = None, False
        for ts, o, h, l, c in rows:
            if ts < start:
                continue
            if (l <= p) if buy else (h >= p):  # ek hi candle mein fill aur TP ho to pehle fill
                fill_ts = ts
                break
            if (h >= tp) if buy else (l <= tp):
                tp_first = True
                break

        if fill_ts is not None:
            if armed:
                t["pending"] = False
                t["ts_signal"] = t["armed_ts"]
                t["ts"] = fill_ts - fill_ts % 3600  # SL/TP ginti fill wale ghante se (v12 jaisa)
                _prev_send(f"\U0001F7E1 LIMIT fill: {tag}\nEntry {v9.fmt(p, p)} chhua gaya. "
                           f"Ab SL {v9.fmt(p, t['sl'])} aur TP {v9.fmt(p, t['tp'])} chalu.")
            else:  # signal bheje bina entry chhoo gaya: chup-chaap hata do
                t["out"], t["res"], t["pending"] = "Cancelled", 0.0, False
                t["skip"] = "entry signal se pehle chhua"
            changed = True
            continue

        if tp_first:
            t["out"], t["res"], t["pending"] = "Cancelled", 0.0, False
            if armed:
                _prev_send(f"\u26AA LIMIT cancel: {tag}\nPrice entry tak aaye bina TP ({v9.fmt(p, tp)}) tak chala gaya. "
                           "Order lagaya ho to hata do. Isse result mein nahi gina jayega.")
            else:
                t["skip"] = "entry se pehle TP"
            changed = True
            continue

        if now - t["ts"] > t.get("ttl", 24 * 3600):
            t["out"], t["res"], t["pending"] = "Cancelled", 0.0, False
            if armed:
                _prev_send(f"\u26AA LIMIT cancel: {tag}\nTime khatam, price entry ({v9.fmt(p, p)}) tak nahi aaya. "
                           "Order lagaya ho to hata do. Isse result mein nahi gina jayega.")
            else:
                t["skip"] = "time khatam"
            changed = True
            continue

        if not armed:
            price = rows[-1][4]
            dist = (price - p) if buy else (p - price)
            near = near_dist(t, rows)
            if dist <= near:  # price entry ke paas: ab signal bhejo
                t["armed"], t["armed_ts"] = True, now
                _prev_send(v9.signal_msg(t))
                changed = True
            elif dist <= WATCH_MULT * near:
                near_any = True
    return changed, near_any


def _pending_pass(state, candles, now):  # v12.update_results ise bulata hai (candles ki ab zaroorat nahi)
    process_pending(state, now)


v12.pending_pass = _pending_pass


def _save(state):
    with open(v9.STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)
    try:
        v9.write_journal(state)
    except Exception as e:
        print("v16 journal error:", type(e).__name__, e)


def watch_loop(loop_secs=LOOP_SECS, step=LOOP_STEP, sleep=time.sleep, clock=time.time):
    try:
        with open(v9.STATE_FILE) as f:
            state = json.load(f)
    except Exception as e:
        print("v16 watch: state read error:", e)
        return
    end = clock() + loop_secs
    while True:
        changed, near_any = process_pending(state, int(clock()))
        if changed:
            _save(state)
        if not near_any or clock() + step > end:
            break
        sleep(step)


def main():
    v14.main()
    try:
        watch_loop()
    except Exception as e:  # watch fail ho to bhi run (aur state commit) na tute
        print("v16 watch error:", type(e).__name__, e)


if __name__ == "__main__":
    main()

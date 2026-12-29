"""Signal bot v17 = v16 + CISD ENTRY TRIGGER (user ke kehne pe).

User ne kaha: CISD, CHoCH / MMS se PEHLE aata hai. CHoCH ka intezaar karte hain to entry late ya miss ho jaati hai.
CISD ho gaya = entry pakad lo.

CISD = Change in State of Delivery. BUY ke liye: neeche ki taraf "delivery" wali lagataar bearish (down-close)
candles ki series, phir sell-side liquidity sweep, phir koi candle us series ki PEHLI candle ke OPEN ke upar CLOSE
kare = delivery bearish se bullish ho gayi. SELL ke liye bilkul ulta (bullish series, close uske open ke neeche).

v17 KYA KARTA HAI:
  Pehle bot ko sweep ke baad CHoCH/BOS chahiye hota tha. Ab sweep ke baad CISD YA CHoCH/BOS, dono mein se jo pehle
  aaye, wahi confirmation hai. Matlab CISD hote hi setup aage badhta hai, CHoCH ka wait nahi.
  Baaki rule same: HTF bias, sweep/IDM, strong OB, SL/TP, R:R tier, LIMIT sirf price paas aane pe.
  Telegram pe kuch naya nahi aata (wahi saaf Entry / SL / TP). Trade record mein cisd level save hota hai.

v17 load na ho to launcher v16 chala deta hai.
"""
import json
import time

import signal_bot_v9 as v9
import signal_bot_v16 as v16

MAX_RUN = 5   # delivery series ki zyada se zyada itni candle (warna level bahut door ho jata hai)
SKIP = 2      # sweep candle delivery wali na ho to itni candle peeche tak series dhoondho

_CTX = {}     # abhi kis market / timeframe ka setup check ho raha hai


def find_cisd(rows, d, sweep_idx):
    """{'idx', 'level'} ya None. Sweep ke baad (sweep candle bhi) trade ki direction mein CISD."""
    n = len(rows)
    if sweep_idx is None or n < 3 or not (0 <= sweep_idx < n):
        return None
    buy = d == "BUY"

    def delivery(r):  # BUY setup mein delivery = neeche band hoti candle; SELL mein upar band hoti candle
        return (r[4] < r[1]) if buy else (r[4] > r[1])

    end, skipped = sweep_idx, 0
    while end >= 0 and not delivery(rows[end]):
        end -= 1
        skipped += 1
        if skipped > SKIP:
            return None
    if end < 0:
        return None
    start = end
    while start - 1 >= 0 and delivery(rows[start - 1]) and end - (start - 1) < MAX_RUN:
        start -= 1
    level = rows[start][1]  # series ki pehli candle ka open
    for m in range(max(end + 1, sweep_idx), n):
        c = rows[m][4]
        if (c > level) if buy else (c < level):
            return {"idx": m, "level": level}
    return None


def _cisd_for(data, prof, d, now):
    hi_rows, mid = data[prof["hi"]], data[prof["mid"]]
    a = v9.atr(mid)
    kl = v9.key_levels(mid, hi_rows, prof["mid_secs"], now)
    highs, lows = v9.liq_pools(mid, hi_rows, a, kl)
    sw = v9.find_sweep(mid, d, lows if d == "BUY" else highs)  # v9.find_setup wala hi sweep
    if not sw:
        return None
    return find_cisd(mid, d, sw["idx"])


# ---- CISD ko structure-break (CHoCH) ki jagah confirmation maano
_prev_events = v9.structure_events  # v13: har structure break "CHoCH" label pe


def structure_events(rows, n=3):
    ev = _prev_events(rows, n)
    ctx = _CTX.get("c")
    if not ctx or ctx["mid"] is not rows:  # sirf abhi check ho rahe setup ke candles pe
        return ev
    extra = []
    for d in ("BUY", "SELL"):
        try:
            c = _cisd_for(ctx["data"], ctx["prof"], d, ctx["now"])
        except Exception as e:  # CISD check toote to purana CHoCH wala raasta chalta rahe
            print("v17 cisd error:", type(e).__name__, e)
            c = None
        if c:
            extra.append((c["idx"], "CHoCH", d))
    return sorted(list(ev) + extra, key=lambda e: e[0])


v9.structure_events = structure_events


def _with_ctx(fn, name, data, prof, state, now):
    old = _CTX.get("c")
    _CTX["c"] = {"mid": data[prof["mid"]], "data": data, "prof": prof, "now": now}
    try:
        return fn(name, data, prof, state, now)
    finally:
        if old is None:
            _CTX.pop("c", None)
        else:
            _CTX["c"] = old


_prev_find = v9.find_setup  # v9 / v11 / v12 ka poora chain (normal + LIMIT setup)


def find_setup(name, data, prof, state, now):
    r = _with_ctx(_prev_find, name, data, prof, state, now)
    if r:
        try:
            c = _cisd_for(data, prof, r["sig"], now)
            if c:
                r["cisd"] = c["level"]
        except Exception as e:
            print("v17 cisd record error:", type(e).__name__, e)
    return r


v9.find_setup = find_setup

try:  # diagnosis (state.json funnel) bhi CISD ko maane
    import signal_bot_v10 as v10

    v10.STAGE_TXT["no_choch"] = "sweep ke baad CISD ya CHoCH nahi aaya"
    _prev_scan = v10.scan

    def scan(name, data, prof, state, now):
        return _with_ctx(_prev_scan, name, data, prof, state, now)

    v10.scan = scan
except Exception as e:
    print("v17 funnel patch error:", type(e).__name__, e)


def _closed_ids():
    try:
        with open(v9.STATE_FILE) as f:
            return {t["id"] for t in json.load(f).get("_v9_trades", []) if t.get("out")}
    except Exception:
        return None


def _mark_closed(before):
    """Is run mein band hue signal pe closed_ts likho, taaki mt5_trade pending order cancel kare."""
    if before is None:
        return
    with open(v9.STATE_FILE) as f:
        state = json.load(f)
    new = [t for t in state.get("_v9_trades", []) if t.get("out") and t["id"] not in before and "closed_ts" not in t]
    for t in new:
        t["closed_ts"] = int(time.time())
    if new:
        with open(v9.STATE_FILE, "w") as f:
            json.dump(state, f, indent=2)


def main():
    before = _closed_ids()
    v16.main()
    try:
        _mark_closed(before)
    except Exception as e:
        print("v17 closed_ts error:", type(e).__name__, e)


if __name__ == "__main__":
    main()

"""Setup E (sirf test): NR7 breakout. Na Telegram message, na XM order; result state.json ke "_e" mein.

NR7 = daily candle jiski range pichhli 7 mein sabse chhoti. Agle din high toote to BUY, low toote to SELL,
SL candle ki doosri taraf, TP 2R. Breakout na ho to cancel. Spread nahi gina. Ek pair pe ek trade.
"""
import json
import time

import setup_d

RR = 2.0


def simulate(h1, d1):
    out, free, k = [], 0, 0
    for i in range(6, len(d1)):
        hi, lo = d1[i][2], d1[i][3]
        rng = hi - lo
        if rng <= 0 or any(r[2] - r[3] <= rng for r in d1[i - 6:i]):
            continue
        after = d1[i][0] + 86400
        while k < len(h1) and h1[k][0] < after:
            k += 1
        if k >= len(h1) or h1[k][0] - after > 4 * 86400 or h1[0][0] > after:
            continue  # is din ka 1h data nahi
        end = h1[k][0] + 86400
        tr = None
        for ts, o, h, l, c in h1[k:]:
            if tr is None:
                if ts >= end or ts < free:
                    break
                up, down = h > hi, l < lo
                if not (up or down):
                    continue
                s = 1 if up else -1
                entry = max(o, hi) if up else min(o, lo)  # gap ho to open pe fill
                sl = lo if up else hi
                tp = entry + s * RR * abs(entry - sl)
                tr = {"t": ts, "sig": "BUY" if up else "SELL", "entry": entry, "sl": sl, "tp": tp, "res": None}
                out.append(tr)
                free = float("inf")
                if up and down:  # dono taraf ek hi candle mein: loss maana
                    tr["res"], free = -1.0, ts + 3600
                    break
            if (l <= tr["sl"]) if tr["sig"] == "BUY" else (h >= tr["sl"]):
                tr["res"], free = -1.0, ts + 3600
                break
            if ts > tr["t"] and ((h >= tr["tp"]) if tr["sig"] == "BUY" else (l <= tr["tp"])):
                tr["res"], free = RR, ts + 3600
                break
    return out


def main(v9, path="state.json"):
    with open(path) as f:
        state = json.load(f)
    e = state.setdefault("_e", {})
    start = e.setdefault("start", int(time.time()))
    need_bt = "backtest" not in e
    live = e.setdefault("live", {})
    bt, failed = {}, False
    for name, ticker in v9.MARKETS.items():
        try:
            trs = simulate(v9.fetch(ticker, "1h", "2y" if need_bt else "3mo"), v9.fetch(ticker, "1d", "2y"))
        except Exception as ex:
            failed = True
            print("setup E", name, "error:", type(ex).__name__, ex)
            continue
        if need_bt:
            bt[name] = [t for t in trs if t["t"] < start]
        for t in trs:
            if t["t"] >= start:
                live[f"{name}|{t['t']}"] = t
    if need_bt and not failed:
        e["backtest"] = setup_d.report(bt)
    e["live_summary"] = setup_d.stats(list(live.values()))
    with open(path, "w") as f:
        json.dump(state, f, indent=2)
    print("setup E:", e.get("backtest", {}).get("all"), "live", e["live_summary"])

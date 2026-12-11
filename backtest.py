"""Backtest: bot ke rules purane data pe chala ke dekho kitne trade jeete.

Ye signal_bot.py ke same find_setup() ko purane data pe candle-by-candle chalata hai
(future ka data nahi dekhta). Har signal ke baad dekhta hai ki SL pehle laga ya
TP1 (1:2) pehle. Dono ek hi candle mein ho to loss maana jata hai (conservative).
Spread, commission aur slippage count nahi hote, to asli result thoda kam hoga.

Trigger: repo mein backtest_request.txt file ho aur uska text state.json ke
_bt_done se alag ho. Naya backtest chalana ho to us file ka text badal do.
"""
import os
import time as real_time
import types
from bisect import bisect_right

import signal_bot as sb

PERIOD = {"w1": 7 * 86400, "d1": 86400, "h4": 14400, "h1": 3600, "m15": 900, "m5": 300}
WIN_HI, WIN_MID, WIN_LO = 400, 300, 150
MAX_HOLD = 400  # itni lo-candles mein na SL na TP to band maano
TOTAL_BUDGET = 600  # seconds, taaki agla cron run na takraye
REQUEST_FILE = "backtest_request.txt"


def load_hist(ticker):
    h1 = sb.fetch(ticker, "1h", "730d")
    return {
        "w1": sb.fetch(ticker, "1wk", "10y"),
        "d1": sb.fetch(ticker, "1d", "10y"),
        "h4": sb.resample_4h(h1),
        "h1": h1,
        "m15": sb.fetch(ticker, "15m", "60d"),
        "m5": sb.fetch(ticker, "5m", "60d"),
    }


def run_combo(data, times, prof, deadline):
    lo, mid, hi = data[prof["lo"]], data[prof["mid"]], data[prof["hi"]]
    tl, tm, th = times[prof["lo"]], times[prof["mid"]], times[prof["hi"]]
    pl, pm, ph = PERIOD[prof["lo"]], PERIOD[prof["mid"]], PERIOD[prof["hi"]]
    clock = {"t": 0}
    sb.time = types.SimpleNamespace(time=lambda: clock["t"])
    out = {"n": 0, "win": 0, "loss": 0, "flat": 0, "r": 0.0, "partial": False,
           "A_n": 0, "A_r": 0.0}
    i = 60
    try:
        while i < len(lo) - 2:
            if real_time.time() > deadline:
                out["partial"] = True
                break
            t_close = lo[i][0] + pl
            clock["t"] = t_close
            ih = bisect_right(th, t_close - ph)
            im = bisect_right(tm, t_close - pm)
            hs = hi[max(0, ih - WIN_HI):ih]
            ms = mid[max(0, im - WIN_MID):im]
            ls = lo[max(0, i + 1 - WIN_LO):i + 1]
            res = sb.find_setup(hs, ms, ls, prof)
            if not res:
                i += 1
                continue
            buy = res["signal"] == "BUY"
            sl, tp, sl_d, entry = res["sl"], res["tp1"], res["sl_d"], res["price"]
            r_val = None
            j = i + 1
            end = min(i + MAX_HOLD, len(lo) - 1)
            while j <= end:
                _, _, h, l, c = lo[j]
                hit_sl = l <= sl if buy else h >= sl
                hit_tp = h >= tp if buy else l <= tp
                if hit_sl:  # dono ek saath ho to bhi loss
                    r_val = -1.0
                    break
                if hit_tp:
                    r_val = 2.0
                    break
                j += 1
            if r_val is None:
                c = lo[end][4]
                r_val = max(-1.0, min(2.0, ((c - entry) if buy else (entry - c)) / sl_d))
                out["flat"] += 1
            elif r_val > 0:
                out["win"] += 1
            else:
                out["loss"] += 1
            out["n"] += 1
            out["r"] += r_val
            if res["grade"] == "A":
                out["A_n"] += 1
                out["A_r"] += r_val
            i = min(j, end) + 1
    finally:
        sb.time = real_time
    return out


def summarize(results):
    lines = []
    per_prof = {}
    for (name, pid), r in results.items():
        a = per_prof.setdefault(pid, {"n": 0, "win": 0, "loss": 0, "flat": 0, "r": 0.0,
                                      "A_n": 0, "A_r": 0.0})
        for k in a:
            a[k] += r[k]
    lines.append("\U0001F9EA BACKTEST RESULT (purana data pe test)")
    lines.append("1:2 target pe break-even win rate = 33%. Isse upar matlab strategy fayde mein rahi.")
    lines.append("")
    for pid, a in per_prof.items():
        done = a["win"] + a["loss"]
        wr = (100 * a["win"] / done) if done else 0
        avg = (a["r"] / a["n"]) if a["n"] else 0
        extra = ""
        if a["A_n"]:
            extra = f" | Grade A: {a['A_n']} trade, {a['A_r'] / a['A_n']:+.2f}R"
        lines.append(f"{pid}: {a['n']} trade, win {wr:.0f}%, avg {avg:+.2f}R, total {a['r']:+.1f}R{extra}")
    lines.append("")
    lines.append("Market-wise (trade / win% / total R):")
    for (name, pid), r in results.items():
        if not r["n"]:
            continue
        done = r["win"] + r["loss"]
        wr = (100 * r["win"] / done) if done else 0
        tag = " (adhoora)" if r["partial"] else ""
        lines.append(f"{name} {pid}: {r['n']} / {wr:.0f}% / {r['r']:+.1f}R{tag}")
    lines.append("")
    lines.append(
        "Dhyan: spread aur slippage count nahi hue. 15m/5m ka data sirf pichhle 60 din ka hai, "
        "to us result pe zyada bharosa mat karo. R = SL ka size."
    )
    return "\n".join(lines)


def maybe_run(state, send):
    if not os.path.exists(REQUEST_FILE):
        return
    with open(REQUEST_FILE) as f:
        token = f.read().strip()
    if not token or state.get("_bt_done") == token:
        return
    start = real_time.time()
    deadline_all = start + TOTAL_BUDGET
    combos = len(sb.MARKETS) * len(sb.PROFILES)
    per = TOTAL_BUDGET / combos
    results = {}
    for name, ticker in sb.MARKETS.items():
        try:
            data = load_hist(ticker)
        except Exception as e:
            print("backtest data error:", name, e)
            continue
        times = {k: [r[0] for r in v] for k, v in data.items()}
        for prof in sb.PROFILES:
            try:
                dl = min(deadline_all, real_time.time() + per)
                results[(name, prof["id"])] = run_combo(data, times, prof, dl)
            except Exception as e:
                print("backtest error:", name, prof["id"], e)
    text = summarize(results)
    send(text)
    state["_bt_done"] = token
    state["_bt_result"] = text[:3500]

"""Test only: Gold, har ghante ek trade, TP $1 / $2 / $3. Live bot / Telegram / XM order pe koi asar nahi.
$ = 0.01 lot pe (1 point = $1). Spread $0.24 har trade se kata.
Ek hi 5m candle mein TP aur SL dono chhu jayein to kram pata nahi: 'bura' = SL pehle, 'achha' = TP pehle."""
from bisect import bisect_right

import signal_bot_v9 as v9

SPREAD, TPS, SLS, MAX_BARS = 0.24, (1.0, 2.0, 3.0), (0.5, 1.0, 2.0, 3.0), 288


def trend_4h(h4):
    ends, dirs, e, k = [], [], None, 2 / 21
    for i, (t, o, h, l, c) in enumerate(h4):
        e = c if e is None else c * k + e * (1 - k)
        if i >= 20:
            ends.append(t + 14400)
            dirs.append("BUY" if c > e else "SELL")
    return ends, dirs


def last_1h(h1):
    return [r[0] + 3600 for r in h1], ["BUY" if r[4] >= r[1] else "SELL" for r in h1]


def outcome(rows, i, buy, sl_d, tp=1.0):
    """(bura $, achha $, ambiguous). Entry = candle i ka open."""
    entry = rows[i][1]
    for t, o, h, l, c in rows[i:i + MAX_BARS]:
        hit_tp = h >= entry + tp if buy else l <= entry - tp
        hit_sl = l <= entry - sl_d if buy else h >= entry + sl_d
        if hit_tp and hit_sl:
            return -sl_d - SPREAD, tp - SPREAD, True
        if hit_tp or hit_sl:
            p = (tp if hit_tp else -sl_d) - SPREAD
            return p, p, False
    c = rows[min(i + MAX_BARS, len(rows)) - 1][4]
    p = (c - entry if buy else entry - c) - SPREAD
    return p, p, False


def run(m5, signal, sl_d, tp):
    ends, dirs = signal
    res, seen = [], None
    for i, r in enumerate(m5):
        hour = r[0] // 3600
        if hour == seen:
            continue
        seen = hour
        j = bisect_right(ends, r[0]) - 1  # sirf band ho chuki candle
        if j >= 0:
            res.append(outcome(m5, i, dirs[j] == "BUY", sl_d, tp))
    return res


def line(res):
    n = len(res)
    if not n:
        return "0 trade"
    half = n // 2
    out = []
    for nm, k in (("bura", 0), ("achha", 1)):
        tot = sum(x[k] for x in res)
        a = sum(x[k] for x in res[:half])
        win = 100 * sum(x[k] > 0 for x in res) / n
        out.append(f"  {nm}: jeet {win:.0f}% | total ${tot:+.0f} | aadha-1 ${a:+.0f}, aadha-2 ${tot - a:+.0f}")
    amb = 100 * sum(x[2] for x in res) / n
    return f"{n} trade, ambiguous {amb:.0f}%\n" + "\n".join(out)


def report(m5, h1):
    sigs = (("4H trend (EMA20) ki taraf", trend_4h(v9.resample_4h(h1))), ("pichhli 1H candle ki taraf", last_1h(h1)))
    L = ["HOURLY TEST: Gold futures, 5m data ~60 din, TP $1-3, SL $0.5-3, spread $0.24, 0.01 lot", ""]
    for nm, s in sigs:
        for tp in TPS:
            for sl_d in SLS:
                need = 100 * (sl_d + SPREAD) / (tp + sl_d)
                L.append(f"{nm} | TP ${tp:g} SL ${sl_d:g} (barabar ke liye {need:.0f}% jeet chahiye): " + line(run(m5, s, sl_d, tp)))
        L.append("")
    return "\n".join(L)


def main(path):
    text = report(v9.fetch("GC=F", "5m", "60d"), v9.fetch("GC=F", "1h", "6mo"))
    with open(path, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    print(text)

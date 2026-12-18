"""Backtest v14: bot ke LIVE rules (v13: strict SMC, tier A+/B/C, LIMIT order, sweep ke baad CHoCH/BOS)
purane data pe candle-by-candle chalata hai. Future ka data nahi dekhta: har step pe sirf utni candle milti hain
jo us waqt tak band ho chuki thi.

Har signal ka result 2 tarah se nikalta hai:
  LIVE : bot jaise chalta hai, poora TP ya SL, price +2R jaye to SL entry pe (BE).
  HALF : price 1.5R chhoote to aadha profit book (+0.75R) aur SL entry pe, baaki aadha TP tak.
Spread, commission, slippage count nahi hote, asli result thoda kam hoga. Ek candle mein SL aur TP dono ho to SL maana.

Trigger: backtest14_request.txt push karo ("smoke" = chhota test sirf Gold pe, kuch aur = poora).
Result Telegram pe + backtest14_result.txt mein.
"""
import os
import time
from bisect import bisect_right
from datetime import datetime, timezone

import signal_bot  # noqa: F401  launcher patch: profiles (1H/4H/1D/1W) + session liquidity
import signal_bot_v13  # noqa: F401  v10..v13 ke patch (v9.find_setup chain)
import signal_bot_v9 as v9

REQUEST_FILE = "backtest14_request.txt"
RESULT_FILE = "backtest14_result.txt"
WARM = 400
STEP_H1 = int(os.environ.get("BT_STEP_H1", "1"))  # 1H profile har itne candle pe check
TOTAL_BUDGET = int(os.environ.get("BT_BUDGET", str(110 * 60)))  # seconds
HALF_R = 1.5
MAX_ERR_PRINT = 5


def month_end(ts):
    d = datetime.fromtimestamp(ts, timezone.utc)
    y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    return int(datetime(y, m, 1, tzinfo=timezone.utc).timestamp())


def load_hist(ticker):
    h1 = v9.fetch(ticker, "1h", "730d")
    d1 = v9.fetch(ticker, "1d", "10y")
    w1 = v9.fetch(ticker, "1wk", "10y")
    try:
        m1 = v9.fetch(ticker, "1mo", "10y")
    except Exception as e:
        print(ticker, "monthly data error:", e)
        m1 = []
    return {
        "h1": h1, "d1": d1, "w1": w1, "m1": m1,
        "ends": {
            "d1": [r[0] + 86400 for r in d1],
            "w1": [r[0] + 7 * 86400 for r in w1],
            "m1": [month_end(r[0]) for r in m1],
        },
    }


def window(rows, ends, t, n):
    k = bisect_right(ends, t)  # sirf poori band ho chuki candles
    return rows[max(0, k - n):k]


def simulate(r, H1, j0, t):
    """Signal ke baad ka result. {'cancel'} / {'open'} / {'live_r','half_r','out','exit_ts'}."""
    buy = r["sig"] == "BUY"
    entry, sl, tp, rr = r["entry"], r["sl"], r["tp"], r["rr"]
    risk = abs(entry - sl)
    n = len(H1)
    j = j0
    if r.get("pending"):  # limit order: fill, ya TP bina fill / time khatam = cancel
        end_ts = t + r.get("ttl", 86400)
        fill = None
        while j < n:
            ts, o, h, l, c = H1[j]
            if ts >= end_ts:
                break
            if (l <= entry) if buy else (h >= entry):
                fill = j
                break
            if (h >= tp) if buy else (l <= tp):
                break
            j += 1
        if fill is None:
            return {"cancel": True, "exit_ts": H1[min(j, n - 1)][0]}
        j = fill
    if j >= n:
        return {"open": True}
    start_ts = H1[j][0]

    # LIVE: v9.resolve jaisa
    be, live, k = False, None, j
    while k < n:
        ts, o, h, l, c = H1[k]
        cur = entry if be else sl
        hit_sl = (l <= cur) if buy else (h >= cur)
        hit_tp = (h >= tp) if buy else (l <= tp)
        if hit_sl:
            live = ("BE", 0.0, ts) if be else ("SL", -1.0, ts)
            break
        if hit_tp:
            live = ("TP", rr, ts)
            break
        if (h >= entry + v9.BE_R * risk) if buy else (l <= entry - v9.BE_R * risk):
            be = True
        if ts - start_ts > v9.EXPIRE:
            live = ("Invalid", 0.0, ts)
            break
        k += 1
    if live is None:
        return {"open": True}

    # HALF: 1.5R pe aadha profit, SL entry pe, baaki TP tak
    if rr <= HALF_R + 0.1:
        half = live[1]
    else:
        t1 = entry + HALF_R * risk if buy else entry - HALF_R * risk
        stage, half, k = 0, None, j
        while k < n:
            ts, o, h, l, c = H1[k]
            cur = sl if stage == 0 else entry
            hit_sl = (l <= cur) if buy else (h >= cur)
            hit_tp = (h >= tp) if buy else (l <= tp)
            hit_t1 = (h >= t1) if buy else (l <= t1)
            if hit_sl:
                half = -1.0 if stage == 0 else 0.75
                break
            if hit_tp:
                half = 0.75 + 0.5 * rr
                break
            if stage == 0 and hit_t1:
                stage = 1
            if ts - start_ts > v9.EXPIRE:
                half = 0.0 if stage == 0 else 0.75
                break
            k += 1
        if half is None:
            return {"open": True}
    return {"out": live[0], "live_r": live[1], "half_r": half, "exit_ts": live[2], "fill_ts": start_ts}


def run_market(name, hist, deadline, start_i=None):
    H1 = hist["h1"]
    ends = hist["ends"]
    profs = {p["id"]: p for p in v9.PROFILES}
    state = {}  # seekhna band: har baar default weights/rules (saaf backtest)
    blocked = {}
    out = {"trades": [], "cancel": 0, "errors": 0, "partial": False, "evals": 0, "t0": None, "t1": None}
    first = max(WARM, start_i or 0)
    for i in range(first, len(H1) - 1):
        if time.time() > deadline:
            out["partial"] = True
            break
        t = H1[i][0] + 3600
        todo = []
        if (i - first) % STEP_H1 == 0:
            todo.append("H1")
        if (t - 3600) % 14400 == 0:  # 4H candle abhi band hui (live bot band candle hi dekhta hai)
            todo.append("H4")
        if t % 86400 == 0:
            todo.append("D1")
            if (t // 86400) % 7 == 0:
                todo.append("W1")
        if not todo:
            continue
        common = {
            "d1": window(hist["d1"], ends["d1"], t, 500),
            "w1": window(hist["w1"], ends["w1"], t, 260),
            "m1": window(hist["m1"], ends["m1"], t, 120),
        }
        for pid in todo:
            if t < blocked.get(pid, 0):
                continue
            if pid == "H1":
                data = dict(common, h1=H1[max(0, i + 1 - 600):i + 1], h4=[])
            elif pid == "H4":
                h1w = H1[max(0, i + 1 - 1500):i + 1]
                data = dict(common, h1=h1w, h4=v9.resample_4h(h1w))
            else:
                data = dict(common, h1=H1[max(0, i + 1 - 50):i + 1], h4=[])
            try:
                out["evals"] += 1
                r = v9.find_setup(name, data, profs[pid], state, t)
            except Exception as e:
                out["errors"] += 1
                if out["errors"] <= MAX_ERR_PRINT:
                    print(name, pid, "find_setup error:", type(e).__name__, e)
                continue
            if out["t0"] is None:
                out["t0"] = t
            out["t1"] = t
            if not r:
                continue
            res = simulate(r, H1, i + 1, t)
            if res.get("open"):
                blocked[pid] = 1 << 60
                continue
            blocked[pid] = max(res["exit_ts"], t + r.get("cool", 0))
            if res.get("cancel"):
                out["cancel"] += 1
                continue
            out["trades"].append({"name": name, "pid": pid, "tier": r.get("tier", "A"), "sig": r["sig"],
                                  "rr": r["rr"], "t": t, "pending": bool(r.get("pending")),
                                  "out": res["out"], "live_r": res["live_r"], "half_r": res["half_r"]})
    return out


def line(ts, key):
    n = len(ts)
    if not n:
        return "0 trade"
    win = sum(1 for x in ts if x[key] > 1e-9)
    loss = sum(1 for x in ts if x[key] < -1e-9)
    flat = n - win - loss
    tot = sum(x[key] for x in ts)
    return f"{n} trade | jeet {100 * win / n:.0f}% | haar {100 * loss / n:.0f}% | BE {100 * flat / n:.0f}% | avg {tot / n:+.2f}R | total {tot:+.1f}R"


def summarize(results, smoke):
    allt = [t for r in results.values() for t in r["trades"]]
    t0s = [r["t0"] for r in results.values() if r["t0"]]
    t1s = [r["t1"] for r in results.values() if r["t1"]]
    days = max((max(t1s) - min(t0s)) / 86400, 1) if t0s and t1s else 1
    cancel = sum(r["cancel"] for r in results.values())
    errs = sum(r["errors"] for r in results.values())
    partial = [n for n, r in results.items() if r["partial"]]
    L = ["\U0001F9EA BACKTEST (live v13 rules, purana data)" + (" [SMOKE TEST]" if smoke else ""),
         f"Period: ~{days / 30:.1f} mahine, {len(results)} market. Spread/slippage count nahi.",
         f"Signal: {len(allt)} trade (~{len(allt) / days * 7:.1f} per hafta), LIMIT cancel: {cancel}"]
    L += ["", "BOT JAISA CHALTA HAI (poora TP, +2R pe BE):", line(allt, "live_r"),
          "", "AADHA PROFIT 1.5R PE (baaki TP tak):", line(allt, "half_r")]
    L += ["", "Quality-wise (bot jaisa):"]
    for k, nm in (("A", "A+ (1:5+)"), ("B", "B (1:3-1:5)"), ("C", "C (1:2-1:3)")):
        L.append(f"{nm}: " + line([t for t in allt if t["tier"] == k], "live_r"))
    L += ["", "Timeframe-wise (bot jaisa):"]
    for pid in ("H1", "H4", "D1", "W1"):
        L.append(f"{pid}: " + line([t for t in allt if t["pid"] == pid], "live_r"))
    L += ["", "Market-wise (bot jaisa):"]
    for nm in results:
        L.append(f"{nm.split(' (')[0]}: " + line([t for t in allt if t["name"] == nm], "live_r"))
    if partial:
        L += ["", "Time khatam, adhoora: " + ", ".join(n.split(" (")[0] for n in partial)]
    if errs:
        L += ["", f"Check error: {errs} baar (log dekho)"]
    return "\n".join(L)


def main():
    token = ""
    if os.path.exists(REQUEST_FILE):
        token = open(REQUEST_FILE).read().strip().lower()
    smoke = "smoke" in token
    markets = {"GOLD (futures)": v9.MARKETS["GOLD (futures)"]} if smoke else dict(v9.MARKETS)
    budget = 600 if smoke else TOTAL_BUDGET
    start = time.time()
    results = {}
    names = list(markets)
    for idx, name in enumerate(names):
        left = len(names) - idx
        deadline = time.time() + (budget - (time.time() - start)) / left
        try:
            hist = load_hist(markets[name])
        except Exception as e:
            print(name, "data error:", type(e).__name__, e)
            continue
        start_i = max(0, len(hist["h1"]) - 2500) if smoke else None
        results[name] = run_market(name, hist, deadline, start_i)
        r = results[name]
        print(name, "done:", len(r["trades"]), "trade,", r["evals"], "checks,", round(time.time() - start), "s")
    text = summarize(results, smoke)
    print(text)
    with open(RESULT_FILE, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    if not smoke:  # smoke test ka result sirf file mein, Telegram pe nahi
        v9.send(text)


if __name__ == "__main__":
    main()

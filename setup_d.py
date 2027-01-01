"""Setup D (sirf test): trend pullback, 4H. Na Telegram message, na XM order; result state.json ke "_d" mein.

BUY: Daily close > EMA200 aur EMA50 > EMA200; 4H EMA20 > EMA50; candle EMA20 tak neeche aaye
aur uske upar hari band ho. SL = pichhli 5 candle ka low - 0.2 ATR, TP = 2R. SELL iska ulta.
Spread/cost nahi gina. Ek pair pe ek time pe ek hi trade.
"""
import json
import time

H4 = 14400
RR = 2.0


def simulate(v9, h1, d1, now):
    h4 = [r for r in v9.resample_4h(h1) if r[0] + H4 <= now]
    if len(h4) < 60 or len(d1) < 210:
        return []
    c4 = [r[4] for r in h4]
    e20, e50 = v9.ema(c4, 20), v9.ema(c4, 50)
    cd = [r[4] for r in d1]
    d50, d200 = v9.ema(cd, 50), v9.ema(cd, 200)
    out, free, j, k = [], 0, -1, 0
    for i in range(50, len(h4)):
        t, o, h, l, c = h4[i]
        end = t + H4
        while j + 1 < len(d1) and d1[j + 1][0] + 86400 <= end:  # sirf poori ho chuki daily candle
            j += 1
        if j < 200 or end < free:
            continue
        if cd[j] > d200[j] and d50[j] > d200[j] and e20[i] > e50[i] and l <= e20[i] < c and c > o:
            s = 1
        elif cd[j] < d200[j] and d50[j] < d200[j] and e20[i] < e50[i] and h >= e20[i] > c and c < o:
            s = -1
        else:
            continue
        a = v9.atr(h4[i - 14:i + 1])
        five = h4[i - 4:i + 1]
        sl = min(r[3] for r in five) - 0.2 * a if s == 1 else max(r[2] for r in five) + 0.2 * a
        risk = (c - sl) * s
        if not 0.5 * a <= risk <= 3 * a:
            continue
        tp = c + s * RR * risk
        tr = {"t": end, "sig": "BUY" if s == 1 else "SELL", "entry": c, "sl": sl, "tp": tp, "res": None}
        free = float("inf")
        while k < len(h1) and h1[k][0] < end:
            k += 1
        for m in range(k, len(h1)):
            ts, _, hi, lo, _ = h1[m]
            if (lo <= sl) if s == 1 else (hi >= sl):  # dono ek candle mein ho to SL pehle
                tr["res"], free = -1.0, ts + 3600
                break
            if (hi >= tp) if s == 1 else (lo <= tp):
                tr["res"], free = RR, ts + 3600
                break
        out.append(tr)
    return out


def stats(trs):
    done = [t for t in trs if t["res"] is not None]
    wins = sum(1 for t in done if t["res"] > 0)
    return {"trades": len(done), "win_pct": round(100 * wins / len(done)) if done else 0,
            "R": round(sum(t["res"] for t in done), 1)}


def report(per_market):
    allt = sorted((t for v in per_market.values() for t in v), key=lambda t: t["t"])
    res = {"all": stats(allt), "pairs": {n: stats(v) for n, v in per_market.items()}}
    if allt:
        a, b = allt[0]["t"], allt[-1]["t"] + 1
        step = (b - a) / 3
        res["periods"] = [stats([t for t in allt if a + i * step <= t["t"] < a + (i + 1) * step]) for i in range(3)]
        res["from"] = time.strftime("%Y-%m-%d", time.gmtime(a))
    return res


def main(v9, path="state.json"):
    with open(path) as f:
        state = json.load(f)
    d = state.setdefault("_d", {})
    now = int(time.time())
    start = d.setdefault("start", now)
    need_bt = "backtest" not in d
    live = d.setdefault("live", {})
    bt, failed = {}, False
    for name, ticker in v9.MARKETS.items():
        try:
            h1 = v9.fetch(ticker, "1h", "2y" if need_bt else "3mo")
            d1 = v9.fetch(ticker, "1d", "5y")
            trs = simulate(v9, h1, d1, now)
        except Exception as e:
            failed = True
            print("setup D", name, "error:", type(e).__name__, e)
            continue
        if need_bt:
            bt[name] = [t for t in trs if t["t"] < start]
        for t in trs:
            if t["t"] < start:
                continue
            key = f"{name}|{t['t']}"
            if key in live or not any(x["res"] is None and k.startswith(name + "|") for k, x in live.items()):
                live[key] = t
        # window se bahar ho chuke khule trade ka result bhi band karo
        for k, x in live.items():
            if k.startswith(name + "|") and x["res"] is None:
                s = 1 if x["sig"] == "BUY" else -1
                for ts, _, hi, lo, _ in h1:
                    if ts < x["t"]:
                        continue
                    if (lo <= x["sl"]) if s == 1 else (hi >= x["sl"]):
                        x["res"] = -1.0
                        break
                    if (hi >= x["tp"]) if s == 1 else (lo <= x["tp"]):
                        x["res"] = RR
                        break
    if need_bt and not failed:
        d["backtest"] = report(bt)
    d["live_summary"] = stats(list(live.values()))
    with open(path, "w") as f:
        json.dump(state, f, indent=2)
    print("setup D:", d.get("backtest", {}).get("all"), "live", d["live_summary"])

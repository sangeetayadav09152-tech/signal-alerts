"""Market scanner (sirf test): forex, Gold, crypto, US stocks. Na Telegram message, na XM order.

state.json ke "_scan" mein:
  board    : har symbol BUYING / SELLING / WAIT (Daily + 4H trend dono same hon tabhi BUYING / SELLING)
  backtest : purane data pe result (har run mein 2 symbol, poora hone pe report)
  live     : aaj se aage ke record-only trade
Setup = wahi 4H sweep + CISD jo v18 mein hai, aur sirf board ki direction mein. Spread / cost nahi gina.
Ek symbol pe ek time pe ek hi trade, same direction mein 2 din cooldown.
"""
import json
import time

import setup_d

H4 = 14400
PER_RUN = 2  # ek run mein itne symbol ka backtest (run lamba na ho)
SYMBOLS = {
    "GOLD": "GC=F", "EURUSD": "EURUSD=X", "GBPUSD": "GBPUSD=X", "GBPJPY": "GBPJPY=X", "USDJPY": "USDJPY=X",
    "AUDUSD": "AUDUSD=X", "USDCAD": "USDCAD=X", "BTCUSD": "BTC-USD", "ETHUSD": "ETH-USD",
    "AAPL": "AAPL", "NVDA": "NVDA", "TSLA": "TSLA", "MSFT": "MSFT", "AMZN": "AMZN",
}


def candles_4h(v9, h1, now):
    end_marker = (10 ** 10, 0, 0, 0, 0)  # aakhri poori ho chuki 4H candle bhi mile
    return [r for r in v9.resample_4h(h1 + [end_marker]) if r[0] + H4 <= now]


def trend(v9, h4, d1):
    a, b = v9.htf_bias(d1), v9.htf_bias(h4[-390:])
    if a and a == b:
        return "BUYING" if a == "BUY" else "SELLING"
    return "WAIT"


def close_trade(tr, h1):
    s = 1 if tr["sig"] == "BUY" else -1
    for ts, _, hi, lo, _ in h1:
        if ts < tr["t"]:
            continue
        if (lo <= tr["sl"]) if s == 1 else (hi >= tr["sl"]):  # dono ek candle mein to SL pehle
            tr["res"], tr["end"] = -1.0, ts + 3600
            return tr
        if (hi >= tr["tp"]) if s == 1 else (lo <= tr["tp"]):
            tr["res"], tr["end"] = tr["rr"], ts + 3600
            return tr
    return tr


def simulate(v9, scan, prof, name, h1, d1, w1, since, now, last=None):
    """since ke baad band hui har 4H candle pe scan. last = is symbol ka pichhla trade."""
    h4 = candles_4h(v9, h1, now)
    out, i_h1, i_d, i_w = [], 0, 0, 0
    for i in range(len(h4)):
        end = h4[i][0] + H4
        while i_h1 < len(h1) and h1[i_h1][0] < end:
            i_h1 += 1
        while i_d < len(d1) and d1[i_d][0] + 86400 <= end:  # sirf poori candle (future data nahi)
            i_d += 1
        while i_w < len(w1) and w1[i_w][0] + 7 * 86400 <= end:
            i_w += 1
        if end <= since or i < 59 or i_d < 24:
            continue
        if last and (last["res"] is None or end < last["end"]):
            continue
        data = {"h1": h1[max(i_h1 - 10, 0):i_h1], "h4": h4[max(i - 389, 0):i + 1],
                "d1": d1[max(i_d - 500, 0):i_d], "w1": w1[max(i_w - 260, 0):i_w], "m1": []}
        _, r = scan(name, data, prof, {}, end)
        if not r:
            continue
        want = "BUYING" if r["sig"] == "BUY" else "SELLING"
        if trend(v9, data["h4"], data["d1"]) != want:
            continue
        if last and last["sig"] == r["sig"] and end - last["t"] < 2 * 86400:
            continue
        tr = {"t": end, "sig": r["sig"], "entry": r["entry"], "sl": r["sl"], "tp": r["tp"],
              "rr": r["rr"], "res": None, "end": None}
        last = close_trade(tr, h1[i_h1:])
        out.append(last)
    return out


def main(v9, path="state.json", scan=None):
    v18 = None
    if scan is None:
        import signal_bot_v18 as v18
        scan = v18.cisd_scan
        real_live = v18._live_price
        v18._live_price = lambda *a: None  # test mein live price API nahi, candle close hi entry
    try:
        _run(v9, path, scan)
    finally:
        if v18:
            v18._live_price = real_live


def _run(v9, path, scan):
    with open(path) as f:
        state = json.load(f)
    d = state.setdefault("_scan", {})
    now = int(time.time())
    start = d.setdefault("start", now)
    prof = next(p for p in v9.PROFILES if p["id"] == "H4")
    board, live, seen = d.setdefault("board", {}), d.setdefault("live", {}), d.setdefault("seen", {})

    for name, ticker in SYMBOLS.items():
        try:
            h1 = v9.fetch(ticker, "1h", "3mo")
            d1 = v9.fetch(ticker, "1d", "2y")
            h4 = candles_4h(v9, h1, now)
            if not h4:
                continue
            board[name] = trend(v9, h4, [r for r in d1 if r[0] + 86400 <= now])
            mine = live.setdefault(name, [])
            for t in mine:
                if t["res"] is None:
                    close_trade(t, h1)
            end = h4[-1][0] + H4
            since = seen.get(name, start)
            if end > since:  # nayi 4H candle aayi ho tabhi
                w1 = v9.fetch(ticker, "1wk", "5y")
                mine += simulate(v9, scan, prof, name, h1, d1, w1, since, now, mine[-1] if mine else None)
                seen[name] = end
        except Exception as e:
            print("scan", name, "error:", type(e).__name__, e)

    if "backtest" not in d:
        bt, fails = d.setdefault("bt", {}), d.setdefault("fails", {})
        todo = [n for n in SYMBOLS if n not in bt and fails.get(n, 0) < 3]
        for name in todo[:PER_RUN]:
            try:
                t = SYMBOLS[name]
                trs = simulate(v9, scan, prof, name, v9.fetch(t, "1h", "2y"), v9.fetch(t, "1d", "5y"),
                               v9.fetch(t, "1wk", "10y"), 0, start)
                bt[name] = [[x["t"], x["res"]] for x in trs]
            except Exception as e:
                fails[name] = fails.get(name, 0) + 1
                print("scan backtest", name, "error:", type(e).__name__, e)
        if all(n in bt or fails.get(n, 0) >= 3 for n in SYMBOLS):
            d["backtest"] = setup_d.report({n: [{"t": a, "res": b} for a, b in v] for n, v in bt.items()})
            d["backtest"]["skipped"] = [n for n in SYMBOLS if n not in bt]
            del d["bt"]

    d["live_summary"] = setup_d.stats([t for v in live.values() for t in v])
    with open(path, "w") as f:
        json.dump(state, f, indent=2)
    print("scan:", board, "| backtest done:", len(d.get("bt", {})), "| live", d["live_summary"])

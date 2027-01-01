"""Test only: Gold 5m scalping (liquidity sweep + CISD). Live bot / Telegram / XM order pe koi asar nahi.
(File ka naam purana hai taaki backtest_gate badalna na pade.)
BUY: 5m candle pichhle 1 ghante ke low ke neeche jaake wapas upar band ho, phir 6 candle ke andar girawat ke
pehle open ke upar close (CISD). Entry agli candle ke open pe, SL sweep ke piche. SELL iska ulta.
$ = 0.01 lot, spread $0.24. TP aur SL ek hi candle mein: 'bura' = SL pehle, 'achha' = TP pehle."""
from bisect import bisect_right

import signal_bot_v9 as v9

SPREAD, LOOK, WAIT, BUF, MAX_SL, MAX_BARS = 0.24, 12, 6, 0.2, 6.0, 48


def trend_4h(h4):
    ends, dirs, e, k = [], [], None, 2 / 21
    for i, (t, o, h, l, c) in enumerate(h4):
        e = c if e is None else c * k + e * (1 - k)
        if i >= 20:
            ends.append(t + 14400)
            dirs.append("BUY" if c > e else "SELL")
    return ends, dirs


def signals(m5):
    """[(entry_index, buy, sl_price)]. Sirf band candle dekhta hai."""
    out = []
    for j in range(LOOK, len(m5) - 1):
        for buy in (True, False):
            s = 1 if buy else -1
            lvl = min(r[3] for r in m5[j - LOOK:j]) if buy else max(r[2] for r in m5[j - LOOK:j])
            ext = m5[j][3] if buy else m5[j][2]
            if not (s * (lvl - ext) > 0 and s * (m5[j][4] - lvl) > 0):
                continue
            k = j if s * (m5[j][4] - m5[j][1]) < 0 else j - 1
            if s * (m5[k][4] - m5[k][1]) >= 0:
                continue  # sweep se pehle ulti delivery nahi
            while k > 0 and s * (m5[k - 1][4] - m5[k - 1][1]) < 0:
                k -= 1
            cisd = m5[k][1]
            for c in range(j, min(j + WAIT, len(m5) - 1)):
                if s * ((m5[c][3] if buy else m5[c][2]) - ext) < 0:
                    break  # sweep level phir toot gaya
                if s * (m5[c][4] - cisd) > 0:
                    out.append((c + 1, buy, ext - s * BUF))
                    break
    return sorted(out)


def trade(m5, i, buy, sl, target):
    """(bura $, achha $, ambiguous, exit_index) ya None. target: ('usd', 2) ya ('r', 2)."""
    entry = m5[i][1]
    s = 1 if buy else -1
    risk = s * (entry - sl)
    if risk <= 0 or risk > MAX_SL:
        return None
    tp = target[1] if target[0] == "usd" else target[1] * risk
    end = min(i + MAX_BARS, len(m5))
    for x in range(i, end):
        h, l = m5[x][2], m5[x][3]
        hit_tp = s * ((h if buy else l) - entry) >= tp
        hit_sl = s * (entry - (l if buy else h)) >= risk
        if hit_tp and hit_sl:
            return -risk - SPREAD, tp - SPREAD, True, x
        if hit_tp or hit_sl:
            p = (tp if hit_tp else -risk) - SPREAD
            return p, p, False, x
    p = s * (m5[end - 1][4] - entry) - SPREAD
    return p, p, False, end - 1


def run(m5, sigs, trend, session, target):
    res, busy = [], -1
    for i, buy, sl in sigs:
        t = m5[i][0]
        if i <= busy or (session and not 7 <= (t % 86400) // 3600 < 21):
            continue
        if trend:
            n = bisect_right(trend[0], t) - 1
            if n < 0 or (trend[1][n] == "BUY") != buy:
                continue
        r = trade(m5, i, buy, sl, target)
        if r:
            res.append(r)
            busy = r[3]
    return res


def line(res, days):
    n = len(res)
    if not n:
        return "0 trade"
    half = n // 2
    L = [f"{n} trade ({n / days:.1f}/din), ambiguous {100 * sum(x[2] for x in res) / n:.0f}%"]
    for nm, k in (("bura", 0), ("achha", 1)):
        tot = sum(x[k] for x in res)
        a = sum(x[k] for x in res[:half])
        win = 100 * sum(x[k] > 0 for x in res) / n
        L.append(f"  {nm}: jeet {win:.0f}% | total ${tot:+.0f} | aadha-1 ${a:+.0f}, aadha-2 ${tot - a:+.0f}")
    return "\n".join(L)


def report(m5, h1):
    sigs, tr = signals(m5), trend_4h(v9.resample_4h(h1))
    days = max(len({r[0] // 86400 for r in m5}), 1)
    L = [f"SCALP TEST: Gold 5m sweep + CISD, {days} din, spread $0.24, 0.01 lot, SL max $6", ""]
    for tn, t in (("bina trend filter", None), ("4H trend ke saath", tr)):
        for sn, s in (("poora din", False), ("London+NY", True)):
            for gn, g in (("TP $2", ("usd", 2)), ("TP $3", ("usd", 3)), ("TP 2R", ("r", 2))):
                L.append(f"{tn} | {sn} | {gn}: " + line(run(m5, sigs, t, s, g), days))
    return "\n".join(L)


def main(path):
    text = report(v9.fetch("GC=F", "5m", "60d"), v9.fetch("GC=F", "1h", "6mo"))
    with open(path, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    print(text)

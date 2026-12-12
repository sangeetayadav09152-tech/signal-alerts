"""Signal alerts bot v8 - Weekly / Daily / 4 Hour / 1 Hour signals + Market Map + self-learning.

Markets: Gold, EURUSD, GBPUSD, GBPJPY, USDJPY, BTC, ETH.
(v7: Solana jaise chhote coins aur 15 minute ke chhote trade hata diye.)
(v8: learn.py - bot apne har signal ka result track karke khud seekhta hai.)

Har signal mein bada -> medium -> chhota timeframe teeno agree hona chahiye:

  WEEKLY SIGNAL   : trend Weekly, setup Weekly, trigger Daily   (bahut lamba trade)
  DAILY SIGNAL    : trend Weekly, setup Daily,  trigger 4h      (lamba trade)
  4 HOUR SIGNAL   : trend Daily,  setup 4h,     trigger 1h
  1 HOUR SIGNAL   : trend 4h,     setup 1h,     trigger 15m

Trend = EMA50 vs EMA200. Setup = SMC (structure, BOS/CHoCH, liquidity sweep, Order Block
with displacement, FVG retest, premium/discount). Trigger = structure break + RSI.

v6 mein naya (SMC liquidity):
  - Liquidity pools: swing high/low, EQH/EQL (equal highs/lows), pichhla din (PDH/PDL),
    pichhla hafta (PWH/PWL), Asia aur London session ka high/low.
  - Sweep in sab pe pakda jata hai, target bhi in levels tak jata hai.
  - BOS / CHoCH proper detect hota hai.
  - Order Block mein displacement (zor ka move) check hota hai.
  - Killzone (London 07-10 UTC, New York 12-15 UTC) bonus hai.
  - Quality score: sirf MIN_SCORE ya usse upar ke setup hi signal bante hain.

SL zone/sweep ke piche + ATR buffer, target next liquidity (kam se kam 1:2),
target ke aage ke levels bhi bataye jate hain (pips/points ke saath).

MARKET MAP: har market ka seedha naksha - kahan se kahan SELL zone, kahan se
kahan BUY zone, aur paas ki liquidity. 12 ghante mein ek baar (ya bada trend badle to 4 ghante ke baad).

backtest.py: purane data pe rules ka test (backtest_request.txt se chalta hai).
Backtest result alag message mein aata hai, signal ke message mein nahi.

Idea only, not financial advice. Pehle demo mein test karo.
"""
import json
import os
import re
import time

import requests

try:
    import learn
except Exception as _e:  # learn.py na mile to bot pehle jaisa chalta rahe
    print("learn import error:", _e)
    learn = None

MARKETS = {
    "GOLD (futures)": "GC=F",
    "EURUSD": "EURUSD=X",
    "GBPUSD": "GBPUSD=X",
    "GBPJPY": "GBPJPY=X",
    "USDJPY": "USDJPY=X",
    "BTCUSD": "BTC-USD",
    "ETHUSD": "ETH-USD",
}
PROFILES = [
    {"id": "W1", "short": "Weekly", "title": "WEEKLY SIGNAL (bahut bada trade)",
     "hi": "w1", "mid": "w1", "lo": "d1", "labels": ("Weekly", "Weekly", "Daily"),
     "lo_secs": 86400, "cooldown": 7 * 86400, "rr_cap": 15.0, "ext": 3,
     "hold": "Bahut lamba trade hai (hafte se mahine tak).",
     "bt": "abhi test nahi hua. Sirf demo mein."},
    {"id": "D1", "short": "Daily", "title": "DAILY SIGNAL (bada trade)",
     "hi": "w1", "mid": "d1", "lo": "h4", "labels": ("Weekly", "Daily", "4h"),
     "lo_secs": 14400, "cooldown": 2 * 86400, "rr_cap": 15.0, "ext": 3,
     "hold": "Lamba trade hai (kuch din se hafte).",
     "bt": "purana (v5) test KAMZOR tha (win 24%, avg -0.23R). v6 ka naya test chal raha hai. Sirf demo mein, paisa mat lagao."},
    {"id": "H4", "short": "4 Hour", "title": "4 HOUR SIGNAL (medium-bada trade)",
     "hi": "d1", "mid": "h4", "lo": "h1", "labels": ("Daily", "4h", "1h"),
     "lo_secs": 3600, "cooldown": 24 * 3600, "rr_cap": 10.0, "ext": 3,
     "hold": "Kuch din ka trade.",
     "bt": "purana (v5) test break-even ke aas paas tha (win 32%, avg -0.03R). v6 ka naya test chal raha hai. Bahut bharosa mat karo."},
    {"id": "H1", "short": "1 Hour", "title": "1 HOUR SIGNAL (medium trade)",
     "hi": "h4", "mid": "h1", "lo": "m15", "labels": ("4h", "1h", "15m"),
     "lo_secs": 900, "cooldown": 12 * 3600, "rr_cap": 5.0, "ext": 2,
     "hold": "Kuch ghante se 1-2 din ka trade.",
     "bt": "purana (v5) test thoda fayde mein tha (win 36%, avg +0.12R), spread ke baad kam ho sakta hai. v6 ka naya test chal raha hai."},
]
FX_PIP = {"EURUSD": 1e-4, "GBPUSD": 1e-4, "USDJPY": 0.01, "GBPJPY": 0.01}
STATE_FILE = "state.json"
MAP_GAP = 12 * 3600  # market map 12 ghante mein ek baar
MAP_GAP_CHANGE = 4 * 3600  # bada trend badle to kam se kam 4 ghante baad
MIN_SCORE = 4  # quality score (max 9). Isse kam score wale setup signal nahi bante.
MAX_SCORE = 9
LAST_TELEGRAM = {"v": "not called"}


# ---------------------------------------------------------------- data
def fetch(ticker, interval, rng):
    url = "https://query1.finance.yahoo.com/v8/finance/chart/" + ticker
    r = requests.get(
        url,
        params={"interval": interval, "range": rng},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=30,
    )
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    rows = [
        (t, o, h, l, c)
        for t, o, h, l, c in zip(
            res["timestamp"], q["open"], q["high"], q["low"], q["close"]
        )
        if None not in (o, h, l, c)
    ]
    return rows[:-1]  # jo candle abhi ban rahi hai usse hata do


def resample_4h(rows):
    out = []
    cur = None
    for t, o, h, l, c in rows:
        b = t // 14400
        if cur and cur[0] == b:
            cur[2] = max(cur[2], h)
            cur[3] = min(cur[3], l)
            cur[4] = c
        else:
            if cur:
                out.append(tuple(cur))
            cur = [b, o, h, l, c]
    # aakhri bucket adhoora hota hai, isliye drop
    return [(b * 14400, o, h, l, c) for b, o, h, l, c in out]


def load(ticker):
    h1 = fetch(ticker, "1h", "3mo")
    data = {
        "d1": fetch(ticker, "1d", "2y"),
        "h4": resample_4h(h1),
        "h1": h1,
        "m15": fetch(ticker, "15m", "5d"),
    }
    try:
        data["w1"] = fetch(ticker, "1wk", "5y")
    except Exception as e:
        print(ticker, "weekly data error:", e)
        data["w1"] = []
    return data


# ---------------------------------------------------------- indicators
def ema(vals, n):
    k = 2 / (n + 1)
    out = [vals[0]]
    for v in vals[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def rsi(c, n=14):
    g = l = 0.0
    for i in range(1, n + 1):
        d = c[i] - c[i - 1]
        if d >= 0:
            g += d
        else:
            l -= d
    g /= n
    l /= n
    for i in range(n + 1, len(c)):
        d = c[i] - c[i - 1]
        g = (g * (n - 1) + max(d, 0)) / n
        l = (l * (n - 1) + max(-d, 0)) / n
    return 100.0 if l == 0 else 100 - 100 / (1 + g / l)


def atr(rows, n=14):
    trs = []
    for i in range(1, len(rows)):
        h, l = rows[i][2], rows[i][3]
        pc = rows[i - 1][4]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return sum(trs[-n:]) / n


# ----------------------------------------------------------------- SMC
def swings(rows, n=3):
    highs, lows = [], []
    for i in range(n, len(rows) - n):
        h, l = rows[i][2], rows[i][3]
        if h > rows[i - 1][2] and all(h >= rows[j][2] for j in range(i - n, i + n + 1)):
            highs.append((i, h))
        if l < rows[i - 1][3] and all(l <= rows[j][3] for j in range(i - n, i + n + 1)):
            lows.append((i, l))
    return highs, lows


def structure_bias(rows):
    sh, sl = swings(rows)
    if len(sh) < 2 or len(sl) < 2:
        return "RANGE"
    hh = sh[-1][1] > sh[-2][1]
    hl = sl[-1][1] > sl[-2][1]
    if hh and hl:
        return "BUY"
    if not hh and not hl:
        return "SELL"
    return "RANGE"


def structure_events(rows, n=3):
    """BOS / CHoCH: [(candle_index, 'BOS' ya 'CHoCH', 'BUY' ya 'SELL')].
    Candle ka close kisi swing ke paar band ho to break maana jata hai.
    Trend ke saath break = BOS, trend ke ulta break = CHoCH."""
    sh, sl = swings(rows, n)
    events = []
    trend = None
    used_h = used_l = -1
    ih = il = 0
    last_h = last_l = None
    for j in range(len(rows)):
        while ih < len(sh) and sh[ih][0] <= j - n:  # swing tabhi pakka jab n candle baad aa gayi
            last_h = sh[ih]
            ih += 1
        while il < len(sl) and sl[il][0] <= j - n:
            last_l = sl[il]
            il += 1
        c = rows[j][4]
        if last_h is not None and last_h[0] != used_h and c > last_h[1]:
            events.append((j, "CHoCH" if trend == "SELL" else "BOS", "BUY"))
            trend = "BUY"
            used_h = last_h[0]
        elif last_l is not None and last_l[0] != used_l and c < last_l[1]:
            events.append((j, "CHoCH" if trend == "BUY" else "BOS", "SELL"))
            trend = "SELL"
            used_l = last_l[0]
    return events


def recent_event(rows, d, within=25):
    """Sabse taaza BOS/CHoCH agar d ki direction mein hai aur pichhle `within` candle mein hua."""
    ev = structure_events(rows)
    if not ev:
        return None
    j, kind, dr = ev[-1]
    if dr == d and len(rows) - 1 - j <= within:
        return kind
    return None


def _zones(rows, d):
    """Order Block aur FVG zones jo abhi tak valid hain. [(kind, lo, hi, strong)]
    strong = OB ke baad displacement (zor ka move) aaya, ya FVG."""
    sh, sl = swings(rows)
    n = len(rows)
    a = atr(rows)
    zones = []
    if d == "BUY":
        if sl:
            i = sl[-1][0]
            cand = [k for k in range(max(i - 2, 0), i + 1) if rows[k][4] < rows[k][1]]
            k = cand[-1] if cand else i
            lo, hi = rows[k][3], rows[k][2]
            if all(r[4] >= lo for r in rows[i:]):
                nxt = rows[k + 1:k + 4]
                move = (max(r[4] for r in nxt) - hi) if nxt else 0
                zones.append(("OB", lo, hi, move >= 0.8 * a))
        for j in range(n - 1, max(n - 40, 2), -1):
            if rows[j - 2][2] < rows[j][3]:
                lo, hi = rows[j - 2][2], rows[j][3]
                if all(r[3] >= lo for r in rows[j + 1:]):
                    zones.append(("FVG", lo, hi, True))
                    break
    else:
        if sh:
            i = sh[-1][0]
            cand = [k for k in range(max(i - 2, 0), i + 1) if rows[k][4] > rows[k][1]]
            k = cand[-1] if cand else i
            lo, hi = rows[k][3], rows[k][2]
            if all(r[4] <= hi for r in rows[i:]):
                nxt = rows[k + 1:k + 4]
                move = (lo - min(r[4] for r in nxt)) if nxt else 0
                zones.append(("OB", lo, hi, move >= 0.8 * a))
        for j in range(n - 1, max(n - 40, 2), -1):
            if rows[j - 2][3] > rows[j][2]:
                lo, hi = rows[j][2], rows[j - 2][3]
                if all(r[2] <= hi for r in rows[j + 1:]):
                    zones.append(("FVG", lo, hi, True))
                    break
    return zones


def find_zones(rows, d):
    """Order Block aur FVG zones jo abhi tak valid hain. [(kind, lo, hi)]"""
    return [z[:3] for z in _zones(rows, d)]


def zone_touched(z, d, rows_lo, a):
    _, lo, hi = z[:3]
    tol = 0.25 * a
    recent = rows_lo[-8:]
    last = rows_lo[-1][4]
    if d == "BUY":
        return min(r[3] for r in recent) <= hi + tol and last >= lo - tol and last - hi <= a
    return max(r[2] for r in recent) >= lo - tol and last <= hi + tol and lo - last <= a


# ------------------------------------------------- liquidity pools (v6)
def is_high(name):
    return name.endswith(("H", "high"))


def is_low(name):
    return name.endswith(("L", "low"))


def _step(rows):
    ts = [r[0] for r in rows[-21:]]
    if len(ts) < 3:
        return 0
    d = sorted(b - a for a, b in zip(ts, ts[1:]))
    return d[len(d) // 2]


def key_levels(sets, now_ts):
    """Bade liquidity levels: PDH/PDL (pichhla din), PWH/PWL (pichhla hafta),
    Asia aur London session ka high/low. sets = candle lists (pehli list ko tarjeeh).
    -> {naam: price}"""
    out = {}
    today = now_ts // 86400
    week = (today + 3) // 7  # Monday se shuru hone wale hafte ka number
    for rows in sets:
        if not rows:
            continue
        st = _step(rows)
        if st == 0:
            continue
        # pichhla din
        if st < 86400:
            days = {}
            for t, o, h, l, c in rows:
                dy = t // 86400
                if dy < today:
                    x = days.setdefault(dy, [h, l])
                    x[0] = max(x[0], h)
                    x[1] = min(x[1], l)
            if days:
                dy = max(days)
                out.setdefault("PDH", days[dy][0])
                out.setdefault("PDL", days[dy][1])
        elif st < 5 * 86400:
            out.setdefault("PDH", rows[-1][2])
            out.setdefault("PDL", rows[-1][3])
        # pichhla hafta
        if st < 5 * 86400:
            weeks = {}
            for t, o, h, l, c in rows:
                wk = (t // 86400 + 3) // 7
                if wk < week:
                    x = weeks.setdefault(wk, [h, l])
                    x[0] = max(x[0], h)
                    x[1] = min(x[1], l)
            if weeks:
                wk = max(weeks)
                out.setdefault("PWH", weeks[wk][0])
                out.setdefault("PWL", weeks[wk][1])
        else:
            out.setdefault("PWH", rows[-1][2])
            out.setdefault("PWL", rows[-1][3])
        # session high/low (UTC): Asia 00-07, London 07-12. Sirf 1h ya chhote candle se.
        if st <= 3600:
            for nm, (s0, s1) in (("Asia", (0, 7)), ("London", (7, 12))):
                best = {}
                for t, o, h, l, c in rows:
                    dy = t // 86400
                    hr = (t % 86400) // 3600
                    if s0 <= hr < s1 and now_ts >= dy * 86400 + s1 * 3600:
                        x = best.setdefault(dy, [h, l])
                        x[0] = max(x[0], h)
                        x[1] = min(x[1], l)
                if best:
                    dy = max(best)
                    out.setdefault(nm + " high", best[dy][0])
                    out.setdefault(nm + " low", best[dy][1])
    return out


def equal_levels(rows, a):
    """Equal highs (EQH) aur equal lows (EQL): do swing lagbhag ek hi price pe. [(naam, price)]"""
    sh, sl = swings(rows)
    tol = 0.15 * a
    out = []
    for nm, pts, hi in (("EQH", sh[-8:], True), ("EQL", sl[-8:], False)):
        for i in range(len(pts)):
            for j in range(i + 1, len(pts)):
                if abs(pts[i][1] - pts[j][1]) <= tol:
                    lv = max(pts[i][1], pts[j][1]) if hi else min(pts[i][1], pts[j][1])
                    if not any(x[0] == nm and abs(lv - x[1]) <= tol for x in out):
                        out.append((nm, lv))
    return out


def liquidity_sweep2(rows, d, kl, eq):
    """Pichhle 12 candle mein kisi liquidity ke upar/neeche wick nikal ke wapas andar close.
    BUY ke liye neeche wali liquidity, SELL ke liye upar wali.
    -> (sabse door ka wick, naam, bada_level_hai) ya None"""
    sh, sl = swings(rows)
    n = len(rows)
    start = max(n - 12, 0)
    found = []  # (extreme, naam, major)
    if d == "BUY":
        for s, p in sl[-5:]:
            for j in range(max(s + 1, start), n):
                if rows[j][3] < p < rows[j][4]:
                    found.append((rows[j][3], "swing low", False))
        pools = [(k, v) for k, v in kl.items() if is_low(k)] + [(nm, v) for nm, v in eq if nm == "EQL"]
        for nm, p in pools:
            for j in range(start, n):
                if rows[j][3] < p < rows[j][4]:
                    found.append((rows[j][3], nm, True))
        if not found:
            return None
        extreme = min(f[0] for f in found)
    else:
        for s, p in sh[-5:]:
            for j in range(max(s + 1, start), n):
                if rows[j][2] > p > rows[j][4]:
                    found.append((rows[j][2], "swing high", False))
        pools = [(k, v) for k, v in kl.items() if is_high(k)] + [(nm, v) for nm, v in eq if nm == "EQH"]
        for nm, p in pools:
            for j in range(start, n):
                if rows[j][2] > p > rows[j][4]:
                    found.append((rows[j][2], nm, True))
        if not found:
            return None
        extreme = max(f[0] for f in found)
    major = [f for f in found if f[2]]
    pick = major[-1] if major else found[-1]
    return extreme, pick[1], pick[2]


def in_killzone(ts):
    """London killzone 07-10 UTC, New York killzone 12-15 UTC."""
    h = (ts % 86400) // 3600
    return 7 <= h < 10 or 12 <= h < 15


def trigger(rows_lo, d):
    sh, sl = swings(rows_lo, 2)
    closes = [r[4] for r in rows_lo]
    rs = rsi(closes)
    if d == "BUY":
        if not sh:
            return False, rs
        p = sh[-1][1]
        ok = closes[-1] > p and min(closes[-4:-1]) <= p and 40 <= rs <= 72
    else:
        if not sl:
            return False, rs
        p = sl[-1][1]
        ok = closes[-1] < p and max(closes[-4:-1]) >= p and 28 <= rs <= 60
    return ok, rs


def htf_trend(rows):
    if len(rows) < 205:
        return None
    closes = [r[4] for r in rows]
    e50 = ema(closes, 50)[-1]
    e200 = ema(closes, 200)[-1]
    c = closes[-1]
    if e50 > e200 and c > e200:
        return "BUY"
    if e50 < e200 and c < e200:
        return "SELL"
    return None


def trend_word(rows):
    t = htf_trend(rows)
    return "UP" if t == "BUY" else "DOWN" if t == "SELL" else "SIDE"


# ------------------------------------------------------------ analysis
def find_setup(hi_rows, mid, lo_rows, prof):
    if len(hi_rows) < 205 or len(mid) < 80 or len(lo_rows) < 40:
        return None
    # market band / purana data
    if time.time() - (lo_rows[-1][0] + prof["lo_secs"]) > 4 * prof["lo_secs"]:
        return None

    d = htf_trend(hi_rows)
    if not d:
        return None

    a = atr(mid)
    price = lo_rows[-1][4]
    now_ts = lo_rows[-1][0]
    rs_mid = rsi([r[4] for r in mid])

    # liquidity pools
    kl = key_levels([hi_rows, mid], now_ts)
    eq = equal_levels(mid, a)

    # setup TF
    sw_info = liquidity_sweep2(mid, d, kl, eq)
    sw = sw_info[0] if sw_info else None
    bias = structure_bias(mid)
    ev = recent_event(mid, d)
    if bias != d and sw is None and ev is None:
        return None
    if (d == "BUY" and rs_mid > 68) or (d == "SELL" and rs_mid < 32):
        return None
    hi = max(r[2] for r in mid[-60:])
    lo = min(r[3] for r in mid[-60:])
    if hi <= lo:
        return None
    pos = (price - lo) / (hi - lo)  # 0 = discount, 1 = premium
    if (d == "BUY" and pos > 0.5) or (d == "SELL" and pos < 0.5):
        return None
    zones4 = [z for z in _zones(mid, d) if zone_touched(z, d, lo_rows, a)]
    if not zones4:
        return None
    zones = [z[:3] for z in zones4]

    # trigger TF
    ok, rs_lo = trigger(lo_rows, d)
    if not ok:
        return None

    # SL
    if d == "BUY":
        base = min([z[1] for z in zones] + ([sw] if sw else [])) - 0.3 * a
        sl_d = price - base
    else:
        base = max([z[2] for z in zones] + ([sw] if sw else [])) + 0.3 * a
        sl_d = base - price
    sl_d = max(sl_d, 1.2 * a)
    if sl_d > 3 * a:
        return None
    sl = price - sl_d if d == "BUY" else price + sl_d

    # target = next liquidity (swing + EQH/EQL + PDH/PDL + PWH/PWL + session), kam se kam 1:2
    sh_m, sl_m = swings(mid)
    sh_h, sl_h = swings(hi_rows)
    target = None
    if d == "BUY":
        pool = (
            [p for _, p in sh_m + sh_h]
            + [v for k, v in kl.items() if is_high(k)]
            + [v for nm, v in eq if nm == "EQH"]
        )
        levels = sorted(p for p in pool if p > price)
        for p in levels:
            if p - price >= 2 * sl_d:
                target = p
                break
        dist = (target - price) if target else 0
    else:
        pool = (
            [p for _, p in sl_m + sl_h]
            + [v for k, v in kl.items() if is_low(k)]
            + [v for nm, v in eq if nm == "EQL"]
        )
        levels = sorted((p for p in pool if p < price), reverse=True)
        for p in levels:
            if price - p >= 2 * sl_d:
                target = p
                break
        dist = (price - target) if target else 0
    if not target:
        return None
    rr = min(dist / sl_d, prof["rr_cap"])
    tp1 = price + 2 * sl_d if d == "BUY" else price - 2 * sl_d
    tp2 = None
    if rr >= 3:
        tp2 = price + rr * sl_d if d == "BUY" else price - rr * sl_d

    # target ke aage ke liquidity levels
    ref = tp2 if tp2 is not None else tp1
    ext = []
    for p in levels:
        beyond = p > ref + 0.3 * sl_d if d == "BUY" else p < ref - 0.3 * sl_d
        if not beyond:
            continue
        if ext and abs(p - ext[-1]) < 0.5 * sl_d:
            continue
        ext.append(p)
        if len(ext) == prof["ext"]:
            break

    # ---- quality score (max 9)
    score = 0
    why = []
    sweep_name = None
    if sw_info:
        sweep_name = sw_info[1]
        if sw_info[2]:
            score += 2
            why.append(f"{sweep_name} sweep (bada level)")
        else:
            score += 1
            why.append("swing liquidity sweep")
    if bias == d:
        score += 1
        why.append("structure trend ke saath")
    if ev:
        score += 1
        why.append(f"{ev} confirm")
    if any(z[0] == "OB" and z[3] for z in zones4):
        score += 1
        why.append("OB mein displacement")
    if len({z[0] for z in zones4}) == 2:
        score += 1
        why.append("OB + FVG dono")
    if rr >= 3:
        score += 1
        why.append("RR 1:3+")
    if (d == "BUY" and pos <= 0.35) or (d == "SELL" and pos >= 0.65):
        score += 1
        why.append("deep discount" if d == "BUY" else "deep premium")
    if prof["lo_secs"] <= 3600 and in_killzone(now_ts):
        score += 1
        why.append("killzone")
    if score < MIN_SCORE:
        return None
    grade = "A" if score >= 6 else "B"

    return {
        "signal": d, "price": price, "sl": sl, "sl_d": sl_d, "tp1": tp1, "tp2": tp2,
        "rr": rr, "ext": ext, "strong": bias == d, "grade": grade,
        "zones": [z[0] for z in zones], "sweep": sw is not None,
        "sweep_name": sweep_name, "event": ev, "score": score, "why": why,
        "rsi_mid": rs_mid, "rsi_lo": rs_lo, "bias": bias, "prof": prof,
    }


# ------------------------------------------------------------- message
def fmt(price, v):
    dec = 5 if price < 10 else 3 if price < 1000 else 2
    return f"{v:.{dec}f}"


def dist_txt(name, dist):
    dist = abs(dist)
    if name in FX_PIP:
        return f"{dist / FX_PIP[name]:,.0f} pips"
    if name.startswith("GOLD"):
        return f"{dist:,.1f} points" if dist < 10 else f"{dist:,.0f} points"
    if dist >= 100:
        return f"${dist:,.0f}"
    return f"${dist:,.2f}"


def build_msg(name, r):
    p = r["price"]
    prof = r["prof"]
    l_hi, l_mid, l_lo = prof["labels"]
    buy = r["signal"] == "BUY"
    icon = "\U0001F7E2" if buy else "\U0001F534"
    lines = [
        f"{icon} {prof['title']}",
        f"{r['signal']}: {name}   [Grade {r['grade']}, score {r['score']}/{MAX_SCORE}]",
        f"Trend ({l_hi}): {'uptrend' if buy else 'downtrend'} | Setup ({l_mid}): "
        + " + ".join(r["zones"])
        + f" zone retest | Trigger ({l_lo}): structure break",
        "Kyun: " + ", ".join(r["why"]),
        "",
        f"Entry (Yahoo): {fmt(p, p)}",
        f"Stop loss: {fmt(p, r['sl'])}  ({dist_txt(name, r['sl_d'])})",
        f"TP1 (1:2): {fmt(p, r['tp1'])}  (+{dist_txt(name, r['tp1'] - p)}) -> aadhi position band karo, SL entry pe le aao",
    ]
    if r["tp2"] is not None:
        lines.append(
            f"TP2 (1:{r['rr']:.1f}): {fmt(p, r['tp2'])}  (+{dist_txt(name, r['tp2'] - p)}, next liquidity)"
        )
    lines.append(prof["hold"])
    if r["ext"]:
        tail = " Trend strong hai, bacha hissa chhod sakte ho." if r["strong"] else " Trend itna strong nahi, target pe poora nikalo."
        lines.append("Target ke aage ke levels: " + ", ".join(fmt(p, lv) for lv in r["ext"]) + "." + tail)
    else:
        lines.append("Target ke aage koi saaf level nahi, target pe poora nikal lo.")
    lines.append("")
    lines.append(
        "XM ka price alag ho to XM ke price se utni hi doori pe SL/TP lagao. "
        "Ek trade mein account ka 1% se zyada risk mat lo. Pehle demo mein lo."
    )
    return "\n".join(lines)


# ---------------------------------------------------------- market map
def zone_side(rows, price, a, side):
    """side='below' -> BUY zone (price ke neeche), side='above' -> SELL zone (upar)."""
    sh, sl = swings(rows)
    if side == "below":
        zs = [z for z in find_zones(rows, "BUY") if z[2] < price]
        if zs:
            z = max(zs, key=lambda x: x[2])
            return z[0], z[1], z[2]
        lows = [p for _, p in sl if p < price]
        if lows:
            p = max(lows)
            return "support", p - 0.3 * a, p + 0.3 * a
        return None
    zs = [z for z in find_zones(rows, "SELL") if z[1] > price]
    if zs:
        z = min(zs, key=lambda x: x[1])
        return z[0], z[1], z[2]
    highs = [p for _, p in sh if p > price]
    if highs:
        p = min(highs)
        return "resistance", p - 0.3 * a, p + 0.3 * a
    return None


def liq_text(last, kl, eq):
    """Price ke paas ki 2-2 liquidity: upar wali high levels, neeche wali low levels."""
    items = list(kl.items()) + list(eq)
    ups = sorted((v, k) for k, v in items if is_high(k) and v > last)[:2]
    dns = sorted(((v, k) for k, v in items if is_low(k) and v < last), reverse=True)[:2]
    up = ", ".join(f"{k} {fmt(last, v)}" for v, k in ups) or "saaf nahi"
    dn = ", ".join(f"{k} {fmt(last, v)}" for v, k in dns) or "saaf nahi"
    return f"Liquidity upar: {up}\nLiquidity neeche: {dn}"


def map_block(name, data, tw):
    rows = data["h4"][-300:]
    if len(rows) < 60:
        return None
    last = data["m15"][-1][4] if data["m15"] else rows[-1][4]
    a = atr(rows)
    buy_z = zone_side(rows, last, a, "below")
    sell_z = zone_side(rows, last, a, "above")
    lines = [
        f"{name}   abhi: {fmt(last, last)}",
        f"Trend: Weekly {tw['w1']} | Daily {tw['d1']} | 4h {tw['h4']} | 1h {tw['h1']}",
    ]
    if sell_z:
        lines.append(f"SELL zone: {fmt(last, sell_z[1])} se {fmt(last, sell_z[2])} ({sell_z[0]})")
    else:
        lines.append("SELL zone: abhi saaf nahi")
    if buy_z:
        lines.append(f"BUY zone: {fmt(last, buy_z[1])} se {fmt(last, buy_z[2])} ({buy_z[0]})")
    else:
        lines.append("BUY zone: abhi saaf nahi")
    try:
        now_ts = data["m15"][-1][0] if data["m15"] else rows[-1][0]
        kl = key_levels([data["w1"], data["d1"], data["h1"]], now_ts)
        eq = equal_levels(rows, a)
        lines.append(liq_text(last, kl, eq))
    except Exception as e:
        print(name, "liquidity map error:", e)
    t = tw["h4"]
    if t == "DOWN":
        lines.append("Seedha: 4h trend neeche hai. SELL zone tak bounce aaye to SELL dekho. BUY zone pe sirf chhota bounce.")
    elif t == "UP":
        lines.append("Seedha: 4h trend upar hai. BUY zone tak pullback aaye to BUY dekho. SELL zone pe sirf chhota trade.")
    else:
        lines.append("Seedha: trend saaf nahi, range hai. SELL zone se SELL, BUY zone se BUY, chhote target ke saath.")
    return "\n".join(lines)


def send_map(blocks):
    header = "\U0001F5FA MARKET MAP (kahan se kahan SELL / BUY)\n"
    foot = "\nZone = jahan price ruk ke palat sakta hai. Zone ke andar signal aaye tabhi trade lo. Ye guarantee nahi."
    msg = header
    for b in blocks:
        if len(msg) + len(b) + 2 > 3600:
            send(msg)
            msg = ""
        msg += "\n" + b + "\n"
    send(msg + foot)


def send(text):
    raw_token = os.environ.get("TELEGRAM_TOKEN") or ""
    raw_chat = os.environ.get("TELEGRAM_CHAT_ID") or ""
    m = re.search(r"\d{6,}:[A-Za-z0-9_-]{30,}", raw_token)
    c = re.search(r"-?\d+", raw_chat)
    token = m.group(0) if m else ""
    chat = c.group(0) if c else ""
    info = f"raw_token_len={len(raw_token)} token_ok={bool(token)} chat_ok={bool(chat)}"
    print(text)
    if not token or not chat:
        LAST_TELEGRAM["v"] = "not sent: " + info
        print(LAST_TELEGRAM["v"])
        return
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data={"chat_id": chat, "text": text[:4000]},
            timeout=30,
        )
        LAST_TELEGRAM["v"] = f"{r.status_code} {r.text[:60]} | {info}"
    except Exception as e:
        LAST_TELEGRAM["v"] = "request failed: " + type(e).__name__ + " | " + info
    print("Telegram:", LAST_TELEGRAM["v"])


# ---------------------------------------------------------------- main
def main():
    try:
        with open(STATE_FILE) as f:
            state = json.load(f)
    except Exception:
        state = {}
    now = int(time.time())

    # backtest (sirf jab backtest_request.txt naya ho)
    try:
        import backtest

        backtest.maybe_run(state, send)
    except Exception as e:
        print("backtest error:", e)

    cands = []
    map_blocks = []
    trend_key = []
    candles = {}  # learn.py ke liye: har market ke 1h candle
    for name, ticker in MARKETS.items():
        try:
            data = load(ticker)
        except Exception as e:
            print(name, "error:", e)
            continue
        candles[name] = data["h1"]
        tw = {k: trend_word(data[k]) for k in ("w1", "d1", "h4", "h1", "m15")}
        trend_key.append(f"{name}:{tw['w1']}{tw['d1']}{tw['h4']}")
        try:
            b = map_block(name, data, tw)
            if b:
                map_blocks.append(b)
        except Exception as e:
            print(name, "map error:", e)
        for prof in PROFILES:
            try:
                res = find_setup(data[prof["hi"]], data[prof["mid"]], data[prof["lo"]], prof)
            except Exception as e:
                print(name, prof["id"], "error:", e)
                continue
            if not res:
                continue
            key = f"{name}|{prof['id']}"
            prev = state.get(key)
            if (
                isinstance(prev, dict)
                and prev.get("sig") == res["signal"]
                and now - prev.get("ts", 0) < prof["cooldown"]
            ):
                continue
            res["name"] = name
            res["key"] = key
            cands.append(res)

    # self-learning: purane signal ka result dekho, niyam update karo, phir naye signal chhanto
    if learn:
        try:
            learn.update(state, candles, send, now)
            cands = [r for r in cands if learn.allowed(state, r["name"], r, now)]
            learn.maybe_report(state, send, now)
        except Exception as e:
            print("learn error:", e)

    # market map: 12 ghante mein ek baar, ya bada trend badle to 4 ghante baad
    mkey = "|".join(trend_key)
    last_map = state.get("_mapts")
    due = (
        last_map is None
        or now - last_map >= MAP_GAP
        or (state.get("_dashkey") != mkey and now - last_map >= MAP_GAP_CHANGE)
    )
    if map_blocks and due:
        send_map(map_blocks)
        state["_mapts"] = now
        state["_dashkey"] = mkey

    # saare signal ek saath, sabse achha pehle (pehle score, phir RR)
    cands.sort(key=lambda r: (r["score"], r["rr"]), reverse=True)
    if len(cands) > 1:
        send(
            f"\U0001F4CA Is round mein {len(cands)} signal: "
            + ", ".join(
                f"{r['name']} {r['signal']} ({r['prof']['short']}, {r['grade']} {r['score']}/{MAX_SCORE})"
                for r in cands
            )
            + f".\nSabse achha: {cands[0]['name']} ({cands[0]['prof']['short']}). Detail neeche."
        )
    for r in cands:
        send(build_msg(r["name"], r))
        state[r["key"]] = {"sig": r["signal"], "ts": now}
        if learn:
            try:
                learn.record(state, r["name"], r, now)
            except Exception as e:
                print("learn record error:", e)

    if "_v5" not in state:
        send(
            "\u2705 Signal bot v5 chalu ho gaya.\n"
            "Signal: WEEKLY, DAILY, 4 HOUR, 1 HOUR. "
            "Markets: Gold, EURUSD, GBPUSD, GBPJPY, USDJPY, BTC, ETH. "
            "Saath mein MARKET MAP bhi aayega (kahan se kahan SELL, kahan se kahan BUY). "
            "Signal kam aayenge, lekin quality wale. Koi bhi bot 100% sahi nahi hota, demo mein test karo."
        )
        state["_v5"] = True
    if "_v6" not in state:
        send(
            "\u2705 Signal bot v6 chalu ho gaya (SMC upgrade).\n"
            "Naya: liquidity (equal highs/lows, pichhle din aur hafte ka high/low, Asia/London session), "
            "BOS/CHoCH, Order Block displacement, killzone aur quality score. "
            f"Ab sirf score {MIN_SCORE}/{MAX_SCORE} ya usse upar ke setup signal banenge, to signal aur kam aa sakte hain. "
            "Market map mein ab paas ki liquidity bhi dikhegi. "
            "Naya backtest result alag message mein aayega. Koi bhi bot 100% sahi nahi hota, demo mein test karo."
        )
        state["_v6"] = True
    if "_v7" not in state:
        send(
            "\u2705 Signal bot v7 chalu ho gaya.\n"
            "Ab sirf bade markets: Gold, BTC, ETH aur forex. Solana jaise chhote coins aur "
            "15 minute ke chhote trade band. Signal ka message bhi chhota aur saaf hoga."
        )
        state["_v7"] = True
    if "_v8" not in state:
        send(
            "\u2705 Signal bot v8 chalu ho gaya (khud seekhne wala).\n"
            "Ab bot apne har signal ka result (SL ya TP1) track karega aur Telegram pe batayega. "
            "Kam se kam 8 trade band hone ke baad wo khud niyam badlega: kharab chalne wale market/timeframe rokega "
            "aur quality ki seema badhayega. Har hafte ek chhota seekhne ka report bhi aayega."
        )
        state["_v8"] = True
    if LAST_TELEGRAM["v"] != "not called":
        state["_telegram"] = LAST_TELEGRAM["v"]
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


if __name__ == "__main__":
    main()

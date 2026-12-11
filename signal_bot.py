"""Signal alerts bot v2 - multi-timeframe + SMC.

Har ghante GitHub Actions ye script chalata hai. Signal tabhi aata hai jab
teeno timeframe agree karein:

  BADA  (4h): trend, EMA50 vs EMA200. Sirf trend ki direction mein trade.
  MEDIUM(1h): SMC - market structure, liquidity sweep, Order Block, FVG
              retest, premium/discount zone.
  CHHOTA(15m): entry trigger - 15m structure break (CHoCH) + RSI confirm.

SL zone/sweep ke piche + ATR buffer. Target next liquidity (swing high/low),
kam se kam 1:2, zyada se zyada 1:5. Message mein target ke aage ke levels
bhi aate hain (agar price aur aage ja sakta hai).
Saare markets ke signal ek saath bheje jate hain (best pehle). Trade ek hi lo.

Idea only, not financial advice. Pehle demo mein test karo.
"""
import json
import os
import re
import time

import requests

MARKETS = {
    "GOLD (futures)": "GC=F",
    "EURUSD": "EURUSD=X",
    "GBPUSD": "GBPUSD=X",
    "GBPJPY": "GBPJPY=X",
    "USDJPY": "USDJPY=X",
    "BTCUSD": "BTC-USD",
    "ETHUSD": "ETH-USD",
}
STATE_FILE = "state.json"
COOLDOWN = 12 * 3600  # same direction ka signal 12 ghante mein dobara nahi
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


def find_zones(rows, d):
    """Order Block aur FVG zones jo abhi tak valid hain. [(kind, lo, hi)]"""
    sh, sl = swings(rows)
    n = len(rows)
    zones = []
    if d == "BUY":
        if sl:
            i = sl[-1][0]
            cand = [k for k in range(max(i - 2, 0), i + 1) if rows[k][4] < rows[k][1]]
            k = cand[-1] if cand else i
            lo, hi = rows[k][3], rows[k][2]
            if all(r[4] >= lo for r in rows[i:]):
                zones.append(("OB", lo, hi))
        for j in range(n - 1, max(n - 40, 2), -1):
            if rows[j - 2][2] < rows[j][3]:
                lo, hi = rows[j - 2][2], rows[j][3]
                if all(r[3] >= lo for r in rows[j + 1:]):
                    zones.append(("FVG", lo, hi))
                    break
    else:
        if sh:
            i = sh[-1][0]
            cand = [k for k in range(max(i - 2, 0), i + 1) if rows[k][4] > rows[k][1]]
            k = cand[-1] if cand else i
            lo, hi = rows[k][3], rows[k][2]
            if all(r[4] <= hi for r in rows[i:]):
                zones.append(("OB", lo, hi))
        for j in range(n - 1, max(n - 40, 2), -1):
            if rows[j - 2][3] > rows[j][2]:
                lo, hi = rows[j][2], rows[j - 2][3]
                if all(r[2] <= hi for r in rows[j + 1:]):
                    zones.append(("FVG", lo, hi))
                    break
    return zones


def zone_touched(z, d, rows15, a):
    _, lo, hi = z
    tol = 0.25 * a
    recent = rows15[-8:]
    last = rows15[-1][4]
    if d == "BUY":
        return min(r[3] for r in recent) <= hi + tol and last >= lo - tol and last - hi <= a
    return max(r[2] for r in recent) >= lo - tol and last <= hi + tol and lo - last <= a


def liquidity_sweep(rows, d):
    """Pichle 12 candle mein kisi swing ke upar/neeche wick nikal ke wapas andar close."""
    sh, sl = swings(rows)
    n = len(rows)
    best = None
    if d == "BUY":
        for s, p in sl[-5:]:
            for j in range(max(s + 1, n - 12), n):
                if rows[j][3] < p < rows[j][4]:
                    best = rows[j][3] if best is None else min(best, rows[j][3])
    else:
        for s, p in sh[-5:]:
            for j in range(max(s + 1, n - 12), n):
                if rows[j][2] > p > rows[j][4]:
                    best = rows[j][2] if best is None else max(best, rows[j][2])
    return best


def trigger_15m(rows15, d):
    sh, sl = swings(rows15, 2)
    closes = [r[4] for r in rows15]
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


def htf_trend(rows4):
    if len(rows4) < 205:
        return None
    closes = [r[4] for r in rows4]
    e50 = ema(closes, 50)[-1]
    e200 = ema(closes, 200)[-1]
    c = closes[-1]
    if e50 > e200 and c > e200:
        return "BUY"
    if e50 < e200 and c < e200:
        return "SELL"
    return None


# ------------------------------------------------------------ analysis
def analyze(ticker):
    r1 = fetch(ticker, "1h", "3mo")
    r15 = fetch(ticker, "15m", "5d")
    if len(r1) < 250 or len(r15) < 40:
        return None
    # market band/stale data
    if time.time() - (r15[-1][0] + 900) > 3600:
        return None

    r4 = resample_4h(r1)
    d = htf_trend(r4)
    if not d:
        return None

    a = atr(r1)
    price = r15[-1][4]
    closes1 = [r[4] for r in r1]
    rs1 = rsi(closes1)

    # medium TF
    sw = liquidity_sweep(r1, d)
    bias = structure_bias(r1)
    if bias != d and sw is None:
        return None
    if (d == "BUY" and rs1 > 68) or (d == "SELL" and rs1 < 32):
        return None
    hi = max(r[2] for r in r1[-60:])
    lo = min(r[3] for r in r1[-60:])
    if hi <= lo:
        return None
    pos = (price - lo) / (hi - lo)  # 0 = discount, 1 = premium
    if (d == "BUY" and pos > 0.5) or (d == "SELL" and pos < 0.5):
        return None
    zones = [z for z in find_zones(r1, d) if zone_touched(z, d, r15, a)]
    if not zones:
        return None

    # small TF
    ok, rs15 = trigger_15m(r15, d)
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

    # target = next liquidity, kam se kam 1:2
    sh1, sl1 = swings(r1)
    sh4, sl4 = swings(r4)
    target = None
    if d == "BUY":
        levels = sorted(p for _, p in sh1 + sh4 if p > price)
        for p in levels:
            if p - price >= 2 * sl_d:
                target = p
                break
        dist = (target - price) if target else 0
    else:
        levels = sorted((p for _, p in sl1 + sl4 if p < price), reverse=True)
        for p in levels:
            if price - p >= 2 * sl_d:
                target = p
                break
        dist = (price - target) if target else 0
    if not target:
        return None
    rr = min(dist / sl_d, 5.0)
    tp1 = price + 2 * sl_d if d == "BUY" else price - 2 * sl_d
    tp2 = None
    if rr >= 3:
        tp2 = price + rr * sl_d if d == "BUY" else price - rr * sl_d

    # target ke aage ke liquidity levels (agar price aur aage ja sakta hai)
    ref = tp2 if tp2 is not None else tp1
    ext = []
    for p in levels:
        beyond = p > ref + 0.3 * sl_d if d == "BUY" else p < ref - 0.3 * sl_d
        if not beyond:
            continue
        if ext and abs(p - ext[-1]) < 0.5 * sl_d:
            continue
        ext.append(p)
        if len(ext) == 2:
            break

    extras = []
    if sw is not None:
        extras.append("liquidity sweep")
    if len({z[0] for z in zones}) == 2:
        extras.append("OB + FVG dono")
    if rr >= 3:
        extras.append("RR 1:3+")
    if (d == "BUY" and pos <= 0.35) or (d == "SELL" and pos >= 0.65):
        extras.append("deep discount" if d == "BUY" else "deep premium")
    grade = "A" if len(extras) >= 2 else "B"

    return {
        "signal": d,
        "price": price,
        "sl": sl,
        "sl_d": sl_d,
        "tp1": tp1,
        "tp2": tp2,
        "rr": rr,
        "ext": ext,
        "strong": bias == d,
        "grade": grade,
        "zones": [z[0] for z in zones],
        "sweep": sw is not None,
        "extras": extras,
        "rsi1": rs1,
        "rsi15": rs15,
        "bias": bias,
    }


# ------------------------------------------------------------- message
def fmt(price, v):
    dec = 5 if price < 10 else 3 if price < 1000 else 2
    return f"{v:.{dec}f}"


def build_msg(name, r):
    p = r["price"]
    buy = r["signal"] == "BUY"
    icon = "\U0001F7E2" if buy else "\U0001F534"
    up = "uptrend" if buy else "downtrend"
    structure = (
        "structure " + ("bullish" if buy else "bearish")
        if r["bias"] == r["signal"]
        else "structure palat raha hai (sweep ke baad)"
    )
    med = f"{structure}, " + " + ".join(r["zones"]) + " zone retest"
    if r["sweep"]:
        med += ", liquidity sweep hui"
    lines = [
        f"{icon} {r['signal']} signal: {name}  [Grade {r['grade']}]",
        "",
        f"BADA TF (4h): {up}, EMA50 {'>' if buy else '<'} EMA200",
        f"MEDIUM TF (1h): {med}",
        f"CHHOTA TF (15m): structure break, entry trigger (RSI {r['rsi15']:.0f})",
        "",
        f"Entry (Yahoo): {fmt(p, p)}",
        f"Stop loss: {fmt(p, r['sl'])}  ({fmt(p, r['sl_d'])} door)",
        f"TP1 (1:2): {fmt(p, r['tp1'])}  -> yahan aadhi position band karo, SL entry pe le aao",
    ]
    if r["tp2"] is not None:
        lines.append(f"TP2 (1:{r['rr']:.1f}): {fmt(p, r['tp2'])}  (next liquidity)")
    lines.append(f"RSI 1h: {r['rsi1']:.0f}")

    lines.append("")
    way = "upar" if buy else "neeche"
    if r["ext"]:
        lines.append(f"AAGE KA RASTA (target ke baad, {way} ke levels):")
        for i, lv in enumerate(r["ext"], 1):
            lines.append(f"  Level {i}: {fmt(p, lv)}")
        if r["strong"]:
            lines.append(
                "Trend strong hai, to aage jaane ki chance hai. TP2 (ya TP1) pe SL peeche "
                "le aao aur bacha hissa Level 1 tak chhod do. Ya pullback aaye to naya trade lo."
            )
        else:
            lines.append(
                "Trend itna strong nahi hai, to target pe poora nikalna better hai. "
                "Aage ke ye levels sirf dhyan ke liye hain."
            )
    else:
        lines.append(
            "Target ke aage koi saaf liquidity level nahi dikha, target pe poora nikal lo."
        )
    lines.append("(Ye guarantee nahi, sirf agle levels hain.)")

    lines.append("")
    lines.append(
        "XM ka price alag ho toh XM ke current price se utni hi doori pe SL/TP lagao. "
        "Ek trade mein account ka 1% se zyada risk mat lo. Sirf ek idea hai, pehle demo mein lo."
    )
    return "\n".join(lines)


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
            data={"chat_id": chat, "text": text},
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

    cands = []
    for name, ticker in MARKETS.items():
        try:
            res = analyze(ticker)
        except Exception as e:
            print(name, "error:", e)
            continue
        if not res:
            print(name, "no setup")
            continue
        prev = state.get(name)
        if (
            isinstance(prev, dict)
            and prev.get("sig") == res["signal"]
            and now - prev.get("ts", 0) < COOLDOWN
        ):
            print(name, "cooldown")
            continue
        res["name"] = name
        cands.append(res)

    # saare signal ek saath, sabse achha pehle
    cands.sort(key=lambda r: (r["grade"] == "A", r["rr"]), reverse=True)
    if len(cands) > 1:
        send(
            f"\U0001F4CA Is round mein {len(cands)} signal: "
            + ", ".join(f"{r['name']} {r['signal']} ({r['grade']})" for r in cands)
            + f".\nSabse achha: {cands[0]['name']}. Detail neeche."
        )
    for r in cands:
        send(build_msg(r["name"], r))
        state[r["name"]] = {"sig": r["signal"], "ts": now}

    if "_v2" not in state:
        send(
            "\u2705 Signal bot v2 chalu ho gaya (multi-timeframe + SMC).\n"
            "Ab signal tabhi aayega jab 4h trend, 1h SMC setup aur 15m trigger teeno "
            "agree karein. Signal kam aayenge, lekin quality wale. "
            "Koi bhi bot 100% sahi nahi hota, demo mein test karo."
        )
        state["_v2"] = True
    if LAST_TELEGRAM["v"] != "not called":
        state["_telegram"] = LAST_TELEGRAM["v"]
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


if __name__ == "__main__":
    main()

"""Signal bot v9 - STRICT SMC (sirf 4H, 1D, 1W; 1M sirf bias ke liye).

Niyam (user ke):
  1. Sirf 4H aur usse bade timeframe. 1h / 15m ka koi analysis ya signal nahi.
     (1h candle sirf trade ka result track karne aur abhi ka price dekhne ke liye.)
  2. Sirf R:R 1:5 ya usse zyada. Ye sab ek saath zaroori hai (ek bhi fail = signal nahi):
       a) HTF bias clear (structure + EMA50 same side)
       b) Liquidity sweep / IDM hua ho (PDH/PDL, PWH/PWL, EQH/EQL, HTF swing, ya swing liquidity)
       c) Sweep ke BAAD CHoCH (change of character) trade ki direction mein
       d) Strong Order Block (displacement ke saath), price us OB mein retest kar raha ho
       e) SL OB / sweep ke piche (+ATR buffer), TP agle clear liquidity level se PEHLE, R:R >= 1:5
  3. Har signal ka record state.json (_v9_trades) aur journal.csv mein. SL hit pe loss ki wajah likhi jati hai.
     Purane results se feature weights dheere dheere badalte hain, kharab wajah baar baar aaye to niyam tight hote hain.
  4. Telegram: sirf Pair, TF, Direction, Entry, SL, TP, R:R, chhoti wajah. Result (TP / SL / BE) ka update alag.

Idea only, not financial advice. Pehle demo mein test karo.
"""
import csv
import json
import os
import re
import time
from collections import Counter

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
# hi = HTF bias, mid = setup + OB timeframe, up = usse bada TF (extra alignment)
PROFILES = [
    {"id": "H4", "short": "4H", "hi": "d1", "mid": "h4", "up": "w1", "mid_secs": 14400, "cool": 2 * 86400},
    {"id": "D1", "short": "1D", "hi": "w1", "mid": "d1", "up": "m1", "mid_secs": 86400, "cool": 5 * 86400},
    {"id": "W1", "short": "1W", "hi": "m1", "mid": "w1", "up": None, "mid_secs": 7 * 86400, "cool": 14 * 86400},
]
TF_NAME = {"h4": "4H", "d1": "Daily", "w1": "Weekly", "m1": "Monthly"}
STATE_FILE = "state.json"
JOURNAL = "journal.csv"
MIN_RR = 5.0
BE_R = 2.0  # price +2R chala jaye to SL entry pe aata hai (BE)
EXPIRE = 45 * 86400
MIN_CLOSED = 10  # itne band trade ke baad hi weights badlenge
BASE_MIN_SCORE = 3.0
DEFAULT_W = {"major_idm": 2.0, "htf2": 1.5, "deep_pd": 1.0, "fvg": 1.0, "bias_mid": 1.0, "rr_high": 0.5}
FEATURE_TXT = {
    "major_idm": "bade level ka IDM", "htf2": "usse bade TF ka alignment", "deep_pd": "deep premium/discount",
    "fvg": "FVG confluence", "bias_mid": "setup TF structure", "rr_high": "R:R 1:7+",
}
WHY_TXT = {
    "weak_htf": "HTF alignment weak tha",
    "minor_idm": "IDM chhota swing liquidity tha",
    "premature": "entry jaldi thi (SL turant hit)",
    "tight_sl": "SL zyada tight tha",
    "other": "setup sahi tha, market palat gaya",
}
LAST_TELEGRAM = {"v": "not called"}


# ---------------------------------------------------------------- data
def fetch(ticker, interval, rng):
    r = requests.get(
        "https://query1.finance.yahoo.com/v8/finance/chart/" + ticker,
        params={"interval": interval, "range": rng},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=30,
    )
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    rows = [
        (t, o, h, l, c)
        for t, o, h, l, c in zip(res["timestamp"], q["open"], q["high"], q["low"], q["close"])
        if None not in (o, h, l, c)
    ]
    return rows[:-1]  # jo candle abhi ban rahi hai usse hata do


def resample_4h(rows):
    out, cur = [], None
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
    return [(b * 14400, o, h, l, c) for b, o, h, l, c in out]  # aakhri adhoora bucket drop


def load(ticker):
    h1 = fetch(ticker, "1h", "3mo")
    data = {"h1": h1, "h4": resample_4h(h1), "d1": fetch(ticker, "1d", "2y"), "w1": fetch(ticker, "1wk", "5y")}
    try:
        data["m1"] = fetch(ticker, "1mo", "10y")
    except Exception as e:
        print(ticker, "monthly data error:", e)
        data["m1"] = []
    return data


# ---------------------------------------------------------- primitives
def ema(vals, n):
    k = 2 / (n + 1)
    out = [vals[0]]
    for v in vals[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def atr(rows, n=14):
    trs = []
    for i in range(1, len(rows)):
        h, l, pc = rows[i][2], rows[i][3], rows[i - 1][4]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return sum(trs[-n:]) / max(len(trs[-n:]), 1)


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
    """[(candle_index, 'BOS' ya 'CHoCH', 'BUY' ya 'SELL')]. Close swing ke paar band ho to break."""
    sh, sl = swings(rows, n)
    events, trend = [], None
    used_h = used_l = -1
    ih = il = 0
    last_h = last_l = None
    for j in range(len(rows)):
        while ih < len(sh) and sh[ih][0] <= j - n:
            last_h = sh[ih]
            ih += 1
        while il < len(sl) and sl[il][0] <= j - n:
            last_l = sl[il]
            il += 1
        c = rows[j][4]
        if last_h is not None and last_h[0] != used_h and c > last_h[1]:
            events.append((j, "CHoCH" if trend == "SELL" else "BOS", "BUY"))
            trend, used_h = "BUY", last_h[0]
        elif last_l is not None and last_l[0] != used_l and c < last_l[1]:
            events.append((j, "CHoCH" if trend == "BUY" else "BOS", "SELL"))
            trend, used_l = "SELL", last_l[0]
    return events


def htf_bias(rows):
    """Clear HTF bias: structure (HH+HL / LH+LL) aur close EMA50 ke sahi taraf."""
    if len(rows) < 24:
        return None
    b = structure_bias(rows)
    if b == "RANGE":
        return None
    closes = [r[4] for r in rows]
    e = ema(closes, 50 if len(rows) >= 60 else 20)[-1]
    if b == "BUY" and closes[-1] > e:
        return "BUY"
    if b == "SELL" and closes[-1] < e:
        return "SELL"
    return None


# ----------------------------------------------------------- liquidity
def equal_levels(rows, a):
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


def key_levels(mid, hi, mid_secs, now_ts):
    """PDH/PDL (sirf 4H), PWH/PWL (4H, 1D), PMH/PML (1W). Sirf bade levels, session nahi."""
    out = {}
    today = now_ts // 86400
    if mid_secs < 86400:
        days = {}
        for t, o, h, l, c in mid:
            dy = t // 86400
            if dy < today:
                x = days.setdefault(dy, [h, l])
                x[0], x[1] = max(x[0], h), min(x[1], l)
        if days:
            dy = max(days)
            out["PDH"], out["PDL"] = days[dy][0], days[dy][1]
    if mid_secs < 7 * 86400:
        week = (today + 3) // 7
        weeks = {}
        for t, o, h, l, c in mid:
            wk = (t // 86400 + 3) // 7
            if wk < week:
                x = weeks.setdefault(wk, [h, l])
                x[0], x[1] = max(x[0], h), min(x[1], l)
        if weeks:
            wk = max(weeks)
            out["PWH"], out["PWL"] = weeks[wk][0], weeks[wk][1]
    elif hi:
        out["PMH"], out["PML"] = hi[-1][2], hi[-1][3]
    return out


def liq_pools(mid, hi, a, kl):
    """highs / lows: [(naam, price, major, candle_index)]. index -1 = mid TF ke swing se alag level."""
    sh_m, sl_m = swings(mid)
    sh_h, sl_h = swings(hi) if len(hi) >= 10 else ([], [])
    eq = equal_levels(mid, a)
    highs = [("swing high", p, False, i) for i, p in sh_m[-8:]]
    highs += [("HTF swing high", p, True, -1) for _, p in sh_h[-6:]]
    highs += [(k, v, True, -1) for k, v in kl.items() if k.endswith("H")]
    highs += [(nm, v, True, -1) for nm, v in eq if nm == "EQH"]
    lows = [("swing low", p, False, i) for i, p in sl_m[-8:]]
    lows += [("HTF swing low", p, True, -1) for _, p in sl_h[-6:]]
    lows += [(k, v, True, -1) for k, v in kl.items() if k.endswith("L")]
    lows += [(nm, v, True, -1) for nm, v in eq if nm == "EQL"]
    return highs, lows


def find_sweep(rows, d, pools, lookback=15):
    """Pichhle `lookback` candle mein liquidity ke paar wick + wapas andar close (IDM / sweep)."""
    n = len(rows)
    start = max(n - lookback, 0)
    found = []
    for nm, p, major, ix in pools:
        for j in range(max(start, ix + 1), n):
            if d == "BUY" and rows[j][3] < p < rows[j][4]:
                found.append((j, rows[j][3], nm, major))
            elif d == "SELL" and rows[j][2] > p > rows[j][4]:
                found.append((j, rows[j][2], nm, major))
    if not found:
        return None
    pick = max([f for f in found if f[3]] or found, key=lambda f: f[0])
    extreme = min(f[1] for f in found) if d == "BUY" else max(f[1] for f in found)
    return {"idx": pick[0], "extreme": extreme, "name": pick[2], "major": pick[3]}


def order_block(rows, d, sw_idx, ev_idx, a):
    """CHoCH wali move ka Order Block (sweep ke paas ke low/high se pehle ki aakhri ulti candle)."""
    n = len(rows)
    seg = range(max(sw_idx - 2, 0), ev_idx + 1)
    if d == "BUY":
        li = min(seg, key=lambda k: rows[k][3])
        cand = [k for k in range(max(li - 2, 0), li + 1) if rows[k][4] < rows[k][1]]
        k = cand[-1] if cand else li
        lo, hi = rows[k][3], rows[k][2]
        if any(r[4] < lo for r in rows[k + 1:]):
            return None  # OB toot chuka
        nxt = rows[k + 1:k + 4]
        move = (max(r[4] for r in nxt) - hi) if nxt else 0
        fvg = any(rows[j - 2][2] < rows[j][3] for j in range(max(k + 2, 2), n))
    else:
        li = max(seg, key=lambda k: rows[k][2])
        cand = [k for k in range(max(li - 2, 0), li + 1) if rows[k][4] > rows[k][1]]
        k = cand[-1] if cand else li
        lo, hi = rows[k][3], rows[k][2]
        if any(r[4] > hi for r in rows[k + 1:]):
            return None
        nxt = rows[k + 1:k + 4]
        move = (lo - min(r[4] for r in nxt)) if nxt else 0
        fvg = any(rows[j - 2][3] > rows[j][2] for j in range(max(k + 2, 2), n))
    return {"lo": lo, "hi": hi, "strong": move >= 0.8 * a, "fvg": fvg, "idx": k}


# ------------------------------------------------------------ learning
def trades(state):
    return state.setdefault("_v9_trades", [])


def closed(state):
    return [t for t in trades(state) if t.get("out") in ("SL", "TP", "BE")]


def avg(ts):
    return sum(t["res"] for t in ts) / len(ts) if ts else 0.0


def weights(state):
    w = state.setdefault("_v9_w", dict(DEFAULT_W))
    for k, v in DEFAULT_W.items():
        w.setdefault(k, v)
    return w


def rules(state):
    """Loss reasons aur recent result se tight hone wale niyam. Har baar fir se nikalte hain (ulat bhi sakte hain)."""
    tr = closed(state)
    cnt = Counter(t.get("why") for t in [t for t in tr if t["out"] == "SL"][-12:])
    r = {
        "min": BASE_MIN_SCORE,
        "htf2": cnt["weak_htf"] >= 3,
        "major": cnt["minor_idm"] >= 3,
        "buf": 0.3 + (0.15 if cnt["tight_sl"] + cnt["premature"] >= 3 else 0.0),
    }
    last = tr[-15:]
    if len(last) >= MIN_CLOSED and avg(last) < 0:
        r["min"] = BASE_MIN_SCORE + 1.0
    return r


def paused(state, name, pid, now):
    ts = [t for t in closed(state) if t["name"] == name and t["pid"] == pid][-8:]
    if len(ts) < 6 or avg(ts) >= 0:
        return False
    return now - max(t["ts"] for t in ts) < 30 * 86400


def learn_weights(state):
    """Har naye band trade ke baad ek chhota kadam: jis feature wale trade kharab, uska weight kam; achhe to zyada."""
    tr = closed(state)
    if len(tr) < MIN_CLOSED or state.get("_v9_wn", 0) >= len(tr):
        return False
    state["_v9_wn"] = len(tr)
    w = weights(state)
    ts = tr[-30:]
    base = avg(ts)
    changed = False
    for f in DEFAULT_W:
        wi = [t for t in ts if t.get("f", {}).get(f)]
        if len(wi) < 5:
            continue
        diff = avg(wi) - base
        if diff < -0.3 and w[f] > 0:
            w[f] = max(0.0, round(w[f] - 0.25, 2))
            changed = True
        elif diff > 0.3 and w[f] < 3.0:
            w[f] = min(3.0, round(w[f] + 0.25, 2))
            changed = True
    return changed


def loss_reason(t, now_ts):
    f = t.get("f", {})
    if not f.get("htf2"):
        return "weak_htf"
    if not f.get("major_idm"):
        return "minor_idm"
    if now_ts - t["ts"] <= 2 * t["mid_secs"]:
        return "premature"
    if t.get("atr_ratio", 9) < 1.3:
        return "tight_sl"
    return "other"


def resolve(t, rows, now):
    buy = t["sig"] == "BUY"
    risk = abs(t["entry"] - t["sl"])
    be = False
    for ts, o, h, l, c in rows:
        if ts < t["ts"]:
            continue
        cur = t["entry"] if be else t["sl"]
        hit_sl = l <= cur if buy else h >= cur
        hit_tp = h >= t["tp"] if buy else l <= t["tp"]
        if hit_sl:  # ek hi candle mein dono ho to SL pehle maana (conservative)
            return ("BE", 0.0, ts) if be else ("SL", -1.0, ts)
        if hit_tp:
            return "TP", t["rr"], ts
        if (h >= t["entry"] + BE_R * risk) if buy else (l <= t["entry"] - BE_R * risk):
            be = True
    if now - t["ts"] > EXPIRE:
        return "Invalid", 0.0, now
    return None, None, None


# ------------------------------------------------------------ analysis
def find_setup(name, data, prof, state, now):
    hi_rows, mid, h1 = data[prof["hi"]], data[prof["mid"]], data["h1"]
    if len(hi_rows) < 24 or len(mid) < 60 or len(h1) < 10:
        return None
    if now - (h1[-1][0] + 3600) > 8 * 3600:  # market band / purana data
        return None
    d = htf_bias(hi_rows)
    if not d:
        return None
    rl = rules(state)
    w = weights(state)
    a = atr(mid)
    n = len(mid)
    price = h1[-1][4]
    kl = key_levels(mid, hi_rows, prof["mid_secs"], now)
    highs, lows = liq_pools(mid, hi_rows, a, kl)

    # (b) liquidity sweep / IDM
    sw = find_sweep(mid, d, lows if d == "BUY" else highs)
    if not sw:
        return None
    if rl["major"] and not sw["major"]:
        return None
    # (c) CHoCH sweep ke baad
    evs = [e for e in structure_events(mid) if e[2] == d and e[1] == "CHoCH" and e[0] >= sw["idx"] and n - 1 - e[0] <= 10]
    if not evs:
        return None
    ev = evs[-1]
    # (d) strong OB + retest
    ob = order_block(mid, d, sw["idx"], ev[0], a)
    if not ob or not ob["strong"]:
        return None
    tol = 0.25 * a
    post = mid[ev[0]:]
    if d == "BUY":
        if min(r[3] for r in post) > ob["hi"] + tol or not (ob["lo"] - tol <= price <= ob["hi"] + 0.5 * a):
            return None
    else:
        if max(r[2] for r in post) < ob["lo"] - tol or not (ob["lo"] - 0.5 * a <= price <= ob["hi"] + tol):
            return None
    up_b = htf_bias(data[prof["up"]]) if prof["up"] and len(data[prof["up"]]) >= 24 else None
    htf2 = (up_b == d) if prof["up"] else True
    if up_b and up_b != d:
        return None  # usse bada TF ulta - over-risky
    if rl["htf2"] and not htf2:
        return None

    # (e) SL + TP
    if d == "BUY":
        sl = min(ob["lo"], sw["extreme"]) - rl["buf"] * a
        sl_d = price - sl
    else:
        sl = max(ob["hi"], sw["extreme"]) + rl["buf"] * a
        sl_d = sl - price
    sl_d = max(sl_d, 1.0 * a)
    if sl_d > 3 * a:
        return None  # SL bahut door = over-risky
    sl = price - sl_d if d == "BUY" else price + sl_d
    if d == "BUY":
        ext = [p for _, p, mj, _ in highs if mj] + [max(r[2] for r in mid[-60:])]  # external liquidity, chhote internal swing nahi
        ahead = sorted(p for p in ext if p > price + 0.5 * sl_d)
        if not ahead:
            return None
        tp = ahead[0] - 0.1 * a  # clear level se pehle
        rr = (tp - price) / sl_d
    else:
        ext = [p for _, p, mj, _ in lows if mj] + [min(r[3] for r in mid[-60:])]
        ahead = sorted((p for p in ext if p < price - 0.5 * sl_d), reverse=True)
        if not ahead:
            return None
        tp = ahead[0] + 0.1 * a
        rr = (price - tp) / sl_d
    if rr < MIN_RR:
        return None

    hi_ = max(r[2] for r in mid[-60:])
    lo_ = min(r[3] for r in mid[-60:])
    pos = (price - lo_) / (hi_ - lo_) if hi_ > lo_ else 0.5
    feat = {
        "major_idm": bool(sw["major"]),
        "htf2": bool(htf2),
        "deep_pd": (pos <= 0.35) if d == "BUY" else (pos >= 0.65),
        "fvg": bool(ob["fvg"]),
        "bias_mid": structure_bias(mid) == d,
        "rr_high": rr >= 7,
    }
    score = sum(w[k] for k, v in feat.items() if v)
    if score < rl["min"]:
        return None
    why = f"{sw['name']} sweep (IDM) + CHoCH + strong OB" + (" + FVG" if ob["fvg"] else "")
    why += f", {TF_NAME[prof['hi']]} trend {'up' if d == 'BUY' else 'down'}"
    if prof["up"] and htf2:
        why += f", {TF_NAME[prof['up']]} bhi saath"
    return {
        "name": name, "pid": prof["id"], "short": prof["short"], "sig": d, "entry": price, "sl": sl, "tp": tp,
        "rr": round(rr, 2), "score": score, "f": feat, "why_txt": why, "mid_secs": prof["mid_secs"],
        "atr_ratio": round(sl_d / a, 2), "setup": "OB+FVG" if ob["fvg"] else "OB",
        "idm": sw["name"] + (" (major)" if sw["major"] else " (swing)"), "cool": prof["cool"],
    }


# ------------------------------------------------------------- message
def fmt(price, v):
    dec = 5 if price < 10 else 3 if price < 1000 else 2
    return f"{v:.{dec}f}"


def signal_msg(r):
    p = r["entry"]
    icon = "\U0001F7E2" if r["sig"] == "BUY" else "\U0001F534"
    return "\n".join([
        f"{icon} {r['sig']} | {r['name']} | {r['short']}",
        f"Entry: {fmt(p, p)}",
        f"SL: {fmt(p, r['sl'])}",
        f"TP: {fmt(p, r['tp'])}",
        f"R:R: 1:{r['rr']:.1f}",
        "Kyun: " + r["why_txt"],
    ])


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


def write_journal(state):
    cols = ["id", "date_utc", "pair", "tf", "direction", "entry", "sl", "tp", "rr", "setup", "idm",
            "htf_up_aligned", "outcome", "result_R", "loss_reason"]
    try:
        with open(JOURNAL, "w", newline="", encoding="utf-8") as f:
            wr = csv.writer(f)
            wr.writerow(cols)
            for t in trades(state):
                wr.writerow([
                    t.get("id"), time.strftime("%Y-%m-%d %H:%M", time.gmtime(t["ts"])), t["name"], t["short"],
                    t["sig"], t["entry"], t["sl"], t["tp"], t["rr"], t.get("setup"), t.get("idm"),
                    t.get("f", {}).get("htf2"), t.get("out") or "open", t.get("res"), t.get("why") or "",
                ])
    except Exception as e:
        print("journal error:", e)


# ---------------------------------------------------------------- main
def update_results(state, candles, now):
    for t in trades(state):
        if t.get("out"):
            continue
        rows = candles.get(t["name"])
        if not rows:
            continue
        out, res, ts_hit = resolve(t, rows, now)
        if not out:
            continue
        t["out"], t["res"] = out, res
        if out == "SL":
            t["why"] = loss_reason(t, ts_hit)
            send(f"\u274C SL hit: {t['name']} {t['sig']} {t['short']} (-1R)\nWajah: {WHY_TXT[t['why']]}.")
        elif out == "TP":
            send(f"\u2705 TP hit: {t['name']} {t['sig']} {t['short']} (+{t['rr']:.1f}R)")
        elif out == "BE":
            send(f"\u2796 BE: {t['name']} {t['sig']} {t['short']} (SL entry pe laga, 0R)")
        else:
            send(f"\u26AA Invalid: {t['name']} {t['sig']} {t['short']} - {EXPIRE // 86400} din mein na TP na SL, gina nahi jayega.")


def announce_rules(state):
    r = rules(state)
    snap = {"r": r, "w": weights(state)}
    old = state.get("_v9_snap")
    if old == snap:
        return
    state["_v9_snap"] = snap
    if old is None:
        return
    lines = ["\U0001F9E0 Bot ne result se seekha:"]
    for f, v in snap["w"].items():
        ov = old["w"].get(f, v)
        if v != ov:
            lines.append(f"- {FEATURE_TXT[f]} ka weight {ov} se {v}.")
    if r["min"] != old["r"]["min"]:
        lines.append(f"- Minimum score ab {r['min']}.")
    if r["htf2"] and not old["r"]["htf2"]:
        lines.append("- Ab usse bade TF ka alignment zaroori (weak HTF se kai loss).")
    if r["major"] and not old["r"]["major"]:
        lines.append("- Ab sirf bade level ka IDM chalega (chhote swing sweep se kai loss).")
    if r["buf"] != old["r"]["buf"]:
        lines.append(f"- SL buffer ab {r['buf']} ATR (SL tight hone se kai loss).")
    if len(lines) > 1:
        send("\n".join(lines))


def weekly_report(state, now):
    last = state.get("_v9_report")
    if last is None:
        state["_v9_report"] = now
        return
    if now - last < 7 * 86400:
        return
    state["_v9_report"] = now
    ts = [t for t in closed(state) if t["ts"] >= now - 30 * 86400]
    if not ts:
        return
    win = sum(1 for t in ts if t["out"] == "TP")
    be = sum(1 for t in ts if t["out"] == "BE")
    loss = [t for t in ts if t["out"] == "SL"]
    why = Counter(t.get("why") for t in loss).most_common(2)
    avg_rr = sum(t["rr"] for t in ts) / len(ts)
    msg = (
        f"\U0001F4DA Pichhle 30 din: {len(ts)} band trade, {win} TP, {be} BE, {len(loss)} SL. "
        f"Win rate {100 * win / len(ts):.0f}%, average {avg(ts):+.2f}R (average R:R 1:{avg_rr:.1f})."
    )
    if why:
        msg += " Top loss wajah: " + ", ".join(f"{WHY_TXT[k]} ({v})" for k, v in why) + "."
    send(msg)


def main():
    try:
        with open(STATE_FILE) as f:
            state = json.load(f)
    except Exception:
        state = {}
    now = int(time.time())

    datas, candles = {}, {}
    for name, ticker in MARKETS.items():
        try:
            datas[name] = load(ticker)
            candles[name] = datas[name]["h1"]
        except Exception as e:
            print(name, "error:", e)

    update_results(state, candles, now)
    learn_weights(state)
    announce_rules(state)

    cands = []
    for name, data in datas.items():
        for prof in PROFILES:
            try:
                r = find_setup(name, data, prof, state, now)
            except Exception as e:
                print(name, prof["id"], "error:", e)
                continue
            if not r:
                continue
            if paused(state, name, prof["id"], now):
                continue
            if any(t for t in trades(state) if t["name"] == name and t["pid"] == prof["id"] and not t.get("out")):
                continue
            prev = state.get(f"_v9|{name}|{prof['id']}")
            if isinstance(prev, dict) and prev.get("sig") == r["sig"] and now - prev.get("ts", 0) < prof["cool"]:
                continue
            cands.append(r)

    cands.sort(key=lambda r: (r["score"], r["rr"]), reverse=True)
    for r in cands:
        send(signal_msg(r))
        state[f"_v9|{r['name']}|{r['pid']}"] = {"sig": r["sig"], "ts": now}
        state["_v9_seq"] = state.get("_v9_seq", 0) + 1
        rec = dict(r)
        rec.update({"id": state["_v9_seq"], "ts": now, "out": None, "res": None, "why": None})
        rec.pop("why_txt", None)
        rec.pop("cool", None)
        trades(state).append(rec)
    if len(trades(state)) > 400:
        del trades(state)[: len(trades(state)) - 400]

    weekly_report(state, now)
    if "_v9" not in state:
        send(
            "\u2705 Signal bot v9 (strict SMC) chalu.\n"
            "Sirf 4H / 1D / 1W. Sirf R:R 1:5+ jab HTF bias + sweep/IDM + CHoCH + strong OB sab mile. "
            "Signal bahut kam aayenge (kabhi hafte mein 0). Har signal ka record journal.csv mein, "
            "result (TP/SL/BE) Telegram pe, aur 10 trade band hone ke baad bot dheere dheere khud seekhega."
        )
        state["_v9"] = True
    if LAST_TELEGRAM["v"] != "not called":
        state["_telegram"] = LAST_TELEGRAM["v"]
    write_journal(state)
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


if __name__ == "__main__":
    main()

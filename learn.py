"""Self-learning: bot apne har signal ka result track karta hai aur usse seekhta hai.

Kaise kaam karta hai:
  1. Har signal bhejte waqt trade ka record state.json (_trades) mein save hota hai.
  2. Har run pe dekhta hai ki price ne pehle SL choo ya TP1 (1:2). Dono ek hi candle mein ho to
     loss maana jata hai (conservative). 60 din mein na SL na TP to trade "expired", seekhne mein nahi gina jata.
  3. Result Telegram pe aata hai.
  4. Result se bot ye niyam khud badalta hai (kam se kam MIN_CLOSED band trade ke baad hi):
       - Koi market+timeframe combo kharab chal raha hai (average R < 0) -> us combo ko 21 din ke liye rok do.
       - Poora bot kharab chal raha hai (pichhle 20 trade ka average R < 0) -> quality score ki seema badha do.
       - Bina bade-level sweep (EQH/EQL, session, PDH/PDL...) wale trade kharab chal rahe hain -> bade sweep ko zaroori kar do.
  5. Har 7 din mein seekhne ka chhota report aata hai.

Dhyan: ye bot ke apne signals ka result price se nikalta hai (Yahoo data), aapke asli trade ka nahi.
Spread aur slippage count nahi hote. Thode trade pe seekhna pakka nahi hota, isliye MIN_CLOSED rakha hai.
"""
import time

MIN_CLOSED = 8  # itne band trade ke baad hi koi niyam badlega
KEEP = 300  # kitne trade yaad rakhne hain
EXPIRE = 60 * 86400
BASE_SCORE = 4
MAX_SCORE_LIMIT = 7
PAUSE_DAYS = 21
REPORT_GAP = 7 * 86400


def _trades(state):
    return state.setdefault("_trades", [])


def is_major(sweep_name):
    return bool(sweep_name) and sweep_name not in ("swing low", "swing high")


def closed(state):
    return [t for t in _trades(state) if t.get("out") in ("SL", "TP1")]


def _avg(ts):
    return sum(t["res"] for t in ts) / len(ts) if ts else 0.0


# ------------------------------------------------------------- record
def record(state, name, r, now):
    tr = _trades(state)
    tr.append({
        "name": name, "pid": r["prof"]["id"], "short": r["prof"]["short"], "sig": r["signal"],
        "entry": r["price"], "sl": r["sl"], "tp": r["tp1"], "ts": int(now),
        "score": r["score"], "grade": r["grade"], "sweep": r.get("sweep_name"),
        "major": is_major(r.get("sweep_name")), "out": None, "res": None,
    })
    if len(tr) > KEEP:
        del tr[: len(tr) - KEEP]


# ------------------------------------------------------------- rules
def paused(state, name, pid, now):
    ts = [t for t in closed(state) if t["name"] == name and t["pid"] == pid][-12:]
    if len(ts) < MIN_CLOSED or _avg(ts) >= 0:
        return False
    return now - max(t["ts"] for t in ts) < PAUSE_DAYS * 86400


def min_score(state):
    ts = closed(state)[-20:]
    if len(ts) < MIN_CLOSED:
        return BASE_SCORE
    a = _avg(ts)
    if a < -0.4:
        return min(BASE_SCORE + 2, MAX_SCORE_LIMIT)
    if a < 0:
        return min(BASE_SCORE + 1, MAX_SCORE_LIMIT)
    return BASE_SCORE


def need_major(state):
    ts = [t for t in closed(state) if not t.get("major")]
    return len(ts) >= MIN_CLOSED and _avg(ts[-20:]) < 0


def allowed(state, name, r, now):
    if paused(state, name, r["prof"]["id"], now):
        return False
    if r["score"] < min_score(state):
        return False
    if need_major(state) and not is_major(r.get("sweep_name")):
        return False
    return True


def _paused_list(state, now):
    out = []
    seen = set()
    for t in closed(state):
        k = (t["name"], t["pid"])
        if k in seen:
            continue
        seen.add(k)
        if paused(state, t["name"], t["pid"], now):
            out.append(f"{t['name']} {t['short']}")
    return out


# ------------------------------------------------------------- update
def update(state, candles, send, now):
    """candles = {market naam: 1h candle list}. Khule trades ka result nikalta hai."""
    changed = False
    for t in _trades(state):
        if t.get("out"):
            continue
        rows = candles.get(t["name"])
        if not rows:
            continue
        buy = t["sig"] == "BUY"
        out = None
        for ts, o, h, l, c in rows:
            if ts < t["ts"]:
                continue
            hit_sl = l <= t["sl"] if buy else h >= t["sl"]
            hit_tp = h >= t["tp"] if buy else l <= t["tp"]
            if hit_sl:  # dono ek saath ho to bhi loss
                out = "SL"
                break
            if hit_tp:
                out = "TP1"
                break
        if out is None:
            if now - t["ts"] > EXPIRE:
                t["out"] = "expired"
                t["res"] = 0.0
            continue
        t["out"] = out
        t["res"] = 2.0 if out == "TP1" else -1.0
        changed = True
        if out == "TP1":
            send(f"\u2705 RESULT: {t['name']} {t['sig']} ({t['short']}) - TP1 laga, +2R. Bot isse seekh raha hai.")
        else:
            send(f"\u274C RESULT: {t['name']} {t['sig']} ({t['short']}) - SL laga, -1R. Bot isse seekh raha hai.")
    if not changed:
        return
    # niyam badle to batao
    rules = {"min": min_score(state), "major": need_major(state), "paused": sorted(_paused_list(state, now))}
    if state.get("_rules") != rules:
        lines = ["\U0001F9E0 Bot ne apne result se seekha, niyam badle:"]
        if rules["min"] > BASE_SCORE:
            lines.append(f"- Quality score kam se kam {rules['min']}/9 chahiye (pehle {BASE_SCORE}).")
        if rules["major"]:
            lines.append("- Sirf bade liquidity sweep (EQH/EQL, session, PDH/PDL) wale setup chalenge.")
        if rules["paused"]:
            lines.append("- Ye combo 21 din ke liye ruke: " + ", ".join(rules["paused"]) + ".")
        if len(lines) == 1:
            lines.append("- Ab result theek chal raha hai, purane niyam wapas.")
        send("\n".join(lines))
        state["_rules"] = rules


def maybe_report(state, send, now):
    last = state.get("_lreport")
    if last is None:
        state["_lreport"] = now
        return
    if now - last < REPORT_GAP:
        return
    state["_lreport"] = now
    ts = [t for t in closed(state) if t["ts"] >= now - REPORT_GAP]
    if not ts:
        return
    win = sum(1 for t in ts if t["out"] == "TP1")
    send(
        "\U0001F4DA Is hafte ka seekhne ka report: "
        f"{len(ts)} signal band hue, {win} TP1 pe, {len(ts) - win} SL pe, average {_avg(ts):+.2f}R. "
        f"Abhi quality score kam se kam {min_score(state)}/9. "
        "(1:2 target pe break-even ke liye 33% win chahiye.)"
    )

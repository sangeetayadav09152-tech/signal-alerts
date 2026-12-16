"""Signal bot v12 = v11 + LIMIT ORDER signals.

PROBLEM (screenshot mein dikha): bot ko setup ban jaata tha (Sweep + CHoCH + strong OB) par signal tabhi aata tha jab
price us waqt OB zone ke andar ho. Price zone se thoda door ho to sirf "WATCH" aata tha aur trade signal kabhi nahi.
Asli rukawat R:R nahi, yehi "retest ka intezaar" tha.

v12 KYA KARTA HAI:
  Jab setup poora ho (HTF/Daily trend ki direction, sweep, CHoCH, strong OB, bada TF ulta nahi, SL/TP, R:R, score)
  par price abhi zone ke bahar ho, to bot ab ZONE KE EDGE PE LIMIT ORDER signal bhejta hai:
     BUY LIMIT  = OB ke upar wale edge pe,   SELL LIMIT = OB ke neeche wale edge pe.
  R:R usi limit entry se nikalta hai (price abhi ke hisaab se nahi). Quality tier wahi v11 wale (A+ / Achha / Strong),
  koi rule dheela nahi: trend ki direction mein hi, OB fresh (price ne abhi tak zone chhua nahi) hona zaroori.
  - Order fill hua to Telegram pe batata hai, uske baad SL/TP/BE pehle jaise track hote hain.
  - Price zone tak aaye bina TP tak chala gaya, ya time khatam ho gaya, to "LIMIT cancel" message aata hai.
  - Cancel hue trade seekhne (learning) mein nahi gine jaate.
  - WATCH message ka purana "R:R 1:5+" wala text bhi theek kiya (ab 1:2+ quality ke hisaab se).

v12 load na ho to launcher (signal_bot.py) v11 / v10 / v9 chala deta hai.
"""
import json
import time

import signal_bot_v9 as v9
import signal_bot_v10 as v10
import signal_bot_v11 as v11

STATE_FILE = v9.STATE_FILE
MAX_DIST_ATR = 3.0  # limit zone price se zyada se zyada itne ATR door ho (usse door ka setup badal sakta hai)
PENDING_TTL = {"H1": 24 * 3600, "H4": 3 * 86400, "D1": 10 * 86400, "W1": 28 * 86400}


def limit_setup(name, data, prof, state, now):
    """v9.find_setup jaisa hi, par entry = OB zone ka edge (limit order). Sirf tab jab price zone ke bahar ho."""
    hi_rows, mid, h1 = data[prof["hi"]], data[prof["mid"]], data["h1"]
    if len(hi_rows) < 24 or len(mid) < 60 or len(h1) < 10:
        return None
    if now - (h1[-1][0] + 3600) > 8 * 3600:
        return None
    d = v9.htf_bias(hi_rows)  # trend ki direction (1H/4H pe Daily bias)
    if not d:
        return None
    rl = v9.rules(state)
    w = v9.weights(state)
    a = v9.atr(mid)
    n = len(mid)
    price = h1[-1][4]
    kl = v9.key_levels(mid, hi_rows, prof["mid_secs"], now)
    highs, lows = v9.liq_pools(mid, hi_rows, a, kl)

    sw = v9.find_sweep(mid, d, lows if d == "BUY" else highs)
    if not sw:
        return None
    if rl["major"] and not sw["major"]:
        return None
    evs = [e for e in v9.structure_events(mid)
           if e[2] == d and e[1] == "CHoCH" and e[0] >= sw["idx"] and n - 1 - e[0] <= 10]
    if not evs:
        return None
    ev = evs[-1]
    ob = v9.order_block(mid, d, sw["idx"], ev[0], a)
    if not ob or not ob["strong"]:
        return None

    post = mid[ev[0]:]
    if d == "BUY":
        entry = ob["hi"]
        gap = price - entry
        fresh = min(r[3] for r in post) > ob["hi"]  # price ne zone abhi tak chhua nahi
    else:
        entry = ob["lo"]
        gap = entry - price
        fresh = max(r[2] for r in post) < ob["lo"]
    # gap > 0.5 ATR: usse kam gap pe v9 ka normal (market) signal hi kaam karta hai
    if not fresh or gap <= 0.5 * a or gap > MAX_DIST_ATR * a:
        return None

    up_b = v9.htf_bias(data[prof["up"]]) if prof["up"] and len(data[prof["up"]]) >= 24 else None
    htf2 = (up_b == d) if prof["up"] else True
    if up_b and up_b != d:
        return None
    if rl["htf2"] and not htf2:
        return None

    if d == "BUY":
        sl = min(ob["lo"], sw["extreme"]) - rl["buf"] * a
        sl_d = entry - sl
    else:
        sl = max(ob["hi"], sw["extreme"]) + rl["buf"] * a
        sl_d = sl - entry
    sl_d = max(sl_d, 1.0 * a)
    if sl_d > 3 * a:
        return None
    sl = entry - sl_d if d == "BUY" else entry + sl_d
    if d == "BUY":
        ext = [p for _, p, mj, _ in highs if mj] + [max(r[2] for r in mid[-60:])]
        ahead = sorted(p for p in ext if p > max(entry, price) + 0.5 * sl_d)  # TP abhi ke price ke bhi aage ho
        if not ahead:
            return None
        tp = ahead[0] - 0.1 * a
        rr = (tp - entry) / sl_d
    else:
        ext = [p for _, p, mj, _ in lows if mj] + [min(r[3] for r in mid[-60:])]
        ahead = sorted((p for p in ext if p < min(entry, price) - 0.5 * sl_d), reverse=True)
        if not ahead:
            return None
        tp = ahead[0] + 0.1 * a
        rr = (entry - tp) / sl_d
    if rr < v9.MIN_RR:
        return None

    hi_ = max(r[2] for r in mid[-60:])
    lo_ = min(r[3] for r in mid[-60:])
    pos = (entry - lo_) / (hi_ - lo_) if hi_ > lo_ else 0.5
    feat = {
        "major_idm": bool(sw["major"]), "htf2": bool(htf2),
        "deep_pd": (pos <= 0.35) if d == "BUY" else (pos >= 0.65),
        "fvg": bool(ob["fvg"]), "bias_mid": v9.structure_bias(mid) == d, "rr_high": rr >= 7,
    }
    score = sum(w[k] for k, v in feat.items() if v)
    if score < rl["min"]:
        return None
    why = f"{sw['name']} sweep (IDM) + CHoCH + strong OB" + (" + FVG" if ob["fvg"] else "")
    why += f", {v9.TF_NAME[prof['hi']]} trend {'up' if d == 'BUY' else 'down'}"
    if prof["up"] and htf2:
        why += f", {v9.TF_NAME[prof['up']]} bhi saath"
    r = {
        "name": name, "pid": prof["id"], "short": prof["short"], "sig": d, "entry": entry, "sl": sl, "tp": tp,
        "rr": round(rr, 2), "score": score, "f": feat, "why_txt": why, "mid_secs": prof["mid_secs"],
        "atr_ratio": round(sl_d / a, 2), "setup": "OB+FVG" if ob["fvg"] else "OB",
        "idm": sw["name"] + (" (major)" if sw["major"] else " (swing)"), "cool": prof["cool"],
        "pending": True, "cur": price, "ob_lo": ob["lo"], "ob_hi": ob["hi"],
        "ttl": PENDING_TTL.get(prof["id"], 24 * 3600),
    }
    t = v11.tier_of(r, state)  # v11 ke wahi quality rules
    if not t:
        return None
    r["tier"] = t
    return r


# ------------------------------------------------------------ v9 patches
_prev_find = v9.find_setup


def find_setup(name, data, prof, state, now):
    r = _prev_find(name, data, prof, state, now)  # pehle normal (price zone mein) signal
    if r:
        return r
    try:
        return limit_setup(name, data, prof, state, now)
    except Exception as e:
        print("v12 limit_setup", name, prof["id"], "error:", type(e).__name__, e)
        return None


v9.find_setup = find_setup

_prev_msg = v9.signal_msg


def signal_msg(r):
    m = _prev_msg(r)
    if not r.get("pending"):
        return m
    p = r["entry"]
    lines = m.split("\n")
    lines[0] = lines[0].replace(r["sig"], r["sig"] + " LIMIT", 1)
    lines[1] = f"Entry (limit order): {v9.fmt(p, p)}  (price abhi {v9.fmt(p, r['cur'])})"
    lines.append(f"OB zone: {v9.fmt(p, r['ob_lo'])} se {v9.fmt(p, r['ob_hi'])}")
    lines.append("XM mein LIMIT order lagao. Price zone tak na aaye aur TP pehle chhoo le, ya time nikal jaye, "
                 "to bot 'LIMIT cancel' bolega, tab order hata dena.")
    return "\n".join(lines)


v9.signal_msg = signal_msg

_prev_resolve = v9.resolve


def resolve(t, rows, now):
    if t.get("pending"):  # order abhi fill nahi hua, SL/TP ginne ka sawaal hi nahi
        return None, None, None
    return _prev_resolve(t, rows, now)


v9.resolve = resolve


def pending_pass(state, candles, now):
    """Pending limit orders: fill hua, cancel hua (TP bina fill ya time khatam), ya abhi bhi intezaar."""
    for t in v9.trades(state):
        if not t.get("pending") or t.get("out"):
            continue
        rows = candles.get(t["name"])
        if not rows:
            continue
        buy = t["sig"] == "BUY"
        p = t["entry"]
        tag = f"{t['name']} {t['sig']} {t['short']}"
        done = False
        for ts, o, h, l, c in rows:
            if ts < t["ts"]:
                continue
            if (l <= p) if buy else (h >= p):  # ek hi candle mein fill aur TP ho to pehle fill maana
                t["pending"] = False
                t["ts_signal"] = t["ts"]
                t["ts"] = ts  # ab se SL/TP fill ke candle se ginenge
                v9.send(f"\U0001F7E1 LIMIT fill: {tag}\nEntry {v9.fmt(p, p)} chhua gaya. "
                        f"Ab SL {v9.fmt(p, t['sl'])} aur TP {v9.fmt(p, t['tp'])} chalu.")
                done = True
                break
            if (h >= t["tp"]) if buy else (l <= t["tp"]):
                t["out"], t["res"], t["pending"] = "Cancelled", 0.0, False
                v9.send(f"\u26AA LIMIT cancel: {tag}\nPrice entry tak aaye bina TP ({v9.fmt(p, t['tp'])}) tak chala gaya. "
                        "Order lagaya ho to hata do. Isse result mein nahi gina jayega.")
                done = True
                break
        if done:
            continue
        if now - t["ts"] > t.get("ttl", 24 * 3600):
            t["out"], t["res"], t["pending"] = "Cancelled", 0.0, False
            v9.send(f"\u26AA LIMIT cancel: {tag}\nTime khatam, price entry ({v9.fmt(p, p)}) tak nahi aaya. "
                    "Order lagaya ho to hata do. Isse result mein nahi gina jayega.")


_prev_update = v9.update_results


def update_results(state, candles, now):
    try:
        pending_pass(state, candles, now)
    except Exception as e:
        print("v12 pending_pass error:", type(e).__name__, e)
    _prev_update(state, candles, now)


v9.update_results = update_results

# ------------------------------------------------------ WATCH text theek
_prev_watch = v10.watch_msg


def watch_msg(stage, i):
    m = _prev_watch(stage, i)
    return (m.replace("R:R 1:5+ bane tabhi signal aayega",
                      "setup quality aur R:R (1:2+) pass ho tabhi signal aayega")
             .replace("R:R 1:5 se kam", "R:R 1:2 se kam"))


v10.watch_msg = watch_msg


def announce():
    try:
        with open(STATE_FILE) as f:
            state = json.load(f)
    except Exception as e:
        print("v12: state read error:", e)
        return
    if state.get("_v12"):
        return
    v9.send("\u2705 Signal bot v12 chalu.\n"
            "Pehle signal tabhi aata tha jab price OB zone ke andar ho. Ab setup poora ho aur price zone se door ho "
            "to bhi LIMIT order signal aayega (entry zone ke edge pe, SL, TP, R:R ke saath).\n"
            "Trade sirf Daily trend ki direction mein, quality rules wahi (A+ / Achha / Strong). "
            "Fill hone aur cancel hone ka update bhi aayega.")
    state["_v12"] = True
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


def main():
    v11.main()
    try:
        announce()
    except Exception as e:
        print("v12 announce error:", type(e).__name__, e)


if __name__ == "__main__":
    main()

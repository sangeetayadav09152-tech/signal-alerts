"""Signal bot v10 = v9 (strict SMC, bilkul wahi rules) + 3 cheezein:

1. DIAGNOSIS: har check mein pata chalta hai setup kis step pe ruka (bias / sweep / CHoCH / OB / retest / R:R ...).
2. WATCH alert: jab setup lagbhag poora ho (OB ban gaya par retest baaki, ya R:R 1:5 se thoda kam) to "WATCH" message.
   Ye trade signal nahi hai. Sirf pata rahe ki bot kya dekh raha hai.
3. PAPER-TRADE seekhna: lagbhag-poore setups ka result chupke track hota hai (TP / SL), taaki data bole
   ki rule sach mein bahut tight hai ya nahi. Weekly report mein "signal kyun nahi aaye" + paper-trade result.

v9 ke rules (1:5, sweep + CHoCH + strong OB) apne aap dheele NAHI hote. Dheele karne ka faisla user ka.
v10 mein kuch bhi toota to v9 pehle jaisa chalta rahega (signal_bot.py fallback).
"""
import json
import time
from collections import Counter

import signal_bot_v9 as v9

STATE_FILE = v9.STATE_FILE
_cache = {}
_orig_load = v9.load


def _cached_load(ticker):
    if ticker not in _cache:
        _cache[ticker] = _orig_load(ticker)
    return _cache[ticker]


v9.load = _cached_load  # v9.main ka data dobara download na ho

STAGE_TXT = {
    "no_data": "data kam",
    "market_closed": "market band / data purana",
    "bias_unclear": "bade timeframe ka trend clear nahi",
    "no_sweep": "liquidity sweep (IDM) hua hi nahi",
    "minor_sweep": "sweep sirf chhote level ka tha",
    "no_choch": "sweep ke baad CHoCH nahi aaya",
    "no_ob": "Order Block nahi bana ya toot gaya",
    "ob_weak": "Order Block kamzor tha",
    "no_retest": "price OB zone mein wapas nahi aaya",
    "up_tf_against": "usse bada timeframe ulta tha",
    "htf2_needed": "bade TF ka alignment nahi (bot ne rule tight kiya)",
    "sl_far": "SL bahut door padta tha",
    "no_target": "saaf TP liquidity nahi mili",
    "rr_low": "R:R 1:5 se kam tha",
    "score_low": "setup ka score kam tha",
    "SIGNAL": "signal bana",
}
WATCH_STAGES = ("no_retest", "rr_low", "score_low")
SHADOW_STAGES = ("rr_low", "score_low")
MAX_WATCH_PER_RUN = 3


def scan(name, data, prof, state, now):
    """v9.find_setup jaisa hi, par None ki jagah (stage, info) deta hai ki kahan ruka."""
    hi_rows, mid, h1 = data[prof["hi"]], data[prof["mid"]], data["h1"]
    if len(hi_rows) < 24 or len(mid) < 60 or len(h1) < 10:
        return "no_data", None
    if now - (h1[-1][0] + 3600) > 8 * 3600:
        return "market_closed", None
    d = v9.htf_bias(hi_rows)
    if not d:
        return "bias_unclear", None
    rl = v9.rules(state)
    w = v9.weights(state)
    a = v9.atr(mid)
    n = len(mid)
    price = h1[-1][4]
    kl = v9.key_levels(mid, hi_rows, prof["mid_secs"], now)
    highs, lows = v9.liq_pools(mid, hi_rows, a, kl)

    sw = v9.find_sweep(mid, d, lows if d == "BUY" else highs)
    if not sw:
        return "no_sweep", None
    if rl["major"] and not sw["major"]:
        return "minor_sweep", None
    evs = [e for e in v9.structure_events(mid)
           if e[2] == d and e[1] == "CHoCH" and e[0] >= sw["idx"] and n - 1 - e[0] <= 10]
    if not evs:
        return "no_choch", None
    ev = evs[-1]
    ob = v9.order_block(mid, d, sw["idx"], ev[0], a)
    if not ob:
        return "no_ob", None
    if not ob["strong"]:
        return "ob_weak", None

    base = {"name": name, "pid": prof["id"], "short": prof["short"], "sig": d, "entry": price,
            "ob_lo": ob["lo"], "ob_hi": ob["hi"], "mid_secs": prof["mid_secs"], "cool": prof["cool"]}
    tol = 0.25 * a
    post = mid[ev[0]:]
    if d == "BUY":
        bad = min(r[3] for r in post) > ob["hi"] + tol or not (ob["lo"] - tol <= price <= ob["hi"] + 0.5 * a)
    else:
        bad = max(r[2] for r in post) < ob["lo"] - tol or not (ob["lo"] - 0.5 * a <= price <= ob["hi"] + tol)
    if bad:
        return "no_retest", base
    up_b = v9.htf_bias(data[prof["up"]]) if prof["up"] and len(data[prof["up"]]) >= 24 else None
    htf2 = (up_b == d) if prof["up"] else True
    if up_b and up_b != d:
        return "up_tf_against", None
    if rl["htf2"] and not htf2:
        return "htf2_needed", None

    if d == "BUY":
        sl = min(ob["lo"], sw["extreme"]) - rl["buf"] * a
        sl_d = price - sl
    else:
        sl = max(ob["hi"], sw["extreme"]) + rl["buf"] * a
        sl_d = sl - price
    sl_d = max(sl_d, 1.0 * a)
    if sl_d > 3 * a:
        return "sl_far", None
    sl = price - sl_d if d == "BUY" else price + sl_d
    if d == "BUY":
        ext = [p for _, p, mj, _ in highs if mj] + [max(r[2] for r in mid[-60:])]
        ahead = sorted(p for p in ext if p > price + 0.5 * sl_d)
        if not ahead:
            return "no_target", None
        tp = ahead[0] - 0.1 * a
        rr = (tp - price) / sl_d
    else:
        ext = [p for _, p, mj, _ in lows if mj] + [min(r[3] for r in mid[-60:])]
        ahead = sorted((p for p in ext if p < price - 0.5 * sl_d), reverse=True)
        if not ahead:
            return "no_target", None
        tp = ahead[0] + 0.1 * a
        rr = (price - tp) / sl_d
    base.update({"sl": sl, "tp": tp, "rr": round(rr, 2)})
    if rr < v9.MIN_RR:
        return "rr_low", base
    hi_ = max(r[2] for r in mid[-60:])
    lo_ = min(r[3] for r in mid[-60:])
    pos = (price - lo_) / (hi_ - lo_) if hi_ > lo_ else 0.5
    feat = {
        "major_idm": bool(sw["major"]), "htf2": bool(htf2),
        "deep_pd": (pos <= 0.35) if d == "BUY" else (pos >= 0.65),
        "fvg": bool(ob["fvg"]), "bias_mid": v9.structure_bias(mid) == d, "rr_high": rr >= 7,
    }
    score = sum(w[k] for k, v in feat.items() if v)
    if score < rl["min"]:
        return "score_low", base
    return "SIGNAL", base


def watch_msg(stage, i):
    head = f"\U0001F440 WATCH (trade signal nahi) | {i['sig']} | {i['name']} | {i['short']}"
    if stage == "no_retest":
        return (head + "\nSweep + CHoCH + strong OB ban gaya. "
                f"OB zone: {v9.fmt(i['entry'], i['ob_lo'])} se {v9.fmt(i['entry'], i['ob_hi'])}. "
                f"Price abhi {v9.fmt(i['entry'], i['entry'])}.\n"
                "Price is zone mein aaye aur R:R 1:5+ bane tabhi signal aayega.")
    why = "R:R 1:5 se kam" if stage == "rr_low" else "score kam"
    return (head + f"\nSetup lagbhag poora, par {why} (R:R 1:{i['rr']:.1f}). "
            "Bot ise paper-trade mein track kar raha hai. Isme trade lene ki zaroorat nahi.")


def shadow_stats(ts):
    n = len(ts)
    if not n:
        return None
    tp = sum(1 for t in ts if t["out"] == "TP")
    sl = sum(1 for t in ts if t["out"] == "SL")
    return n, tp, sl, sum(t["res"] for t in ts) / n


def weekly_report(state, now, funnel):
    last = state.get("_v10_report")
    if last is None:
        state["_v10_report"] = now
        return
    if now - last < 7 * 86400:
        return
    state["_v10_report"] = now
    real = [t for t in v9.trades(state) if t["ts"] >= now - 7 * 86400]
    watch = state.get("_v10_watch_n", 0)
    lines = ["\U0001F4CA Hafte ka report (v10)", f"Asli signal: {len(real)} | Watch alert: {watch}"]
    skip = ("SIGNAL", "market_closed", "no_data")
    tot = sum(v for k, v in funnel.items() if k not in skip)
    top = [(k, v) for k, v in funnel.most_common() if k not in skip][:3]
    if tot and top:
        lines.append("Signal kyun nahi aaye (sabse badi rukawat):")
        for k, v in top:
            lines.append(f"- {STAGE_TXT[k]}: {100 * v / tot:.0f}% checks")
    sh = [t for t in state.get("_v10_shadow", []) if t.get("out") in ("TP", "SL", "BE")]
    st = shadow_stats(sh)
    if st:
        n, tp, sl, av = st
        lines.append(f"Paper-trade (lagbhag-poore setups): {n} band, {tp} TP, {sl} SL, average {av:+.2f}R.")
        if n >= 12 and av >= 0.4:
            lines.append("Data keh raha hai ki thode kam R:R wale setups bhi fayde mein the. "
                         "Aap bolo to R:R rule dheela karu. Bot khud rule nahi badlega.")
        elif n >= 12 and av < 0:
            lines.append("Paper-trade ghate mein hain, isliye rule tight hi rakhna theek hai.")
    lines.append("Bot ab bhi har asli trade se seekh raha hai (10 band trade ke baad weights badalte hain).")
    v9.send("\n".join(lines))
    state["_v10_funnel"] = {}


def v10_pass():
    try:
        with open(STATE_FILE) as f:
            state = json.load(f)
    except Exception as e:
        print("v10: state read error:", e)
        return
    now = int(time.time())
    funnel = Counter(state.get("_v10_funnel", {}))
    shadows = state.setdefault("_v10_shadow", [])

    for t in shadows:
        if t.get("out"):
            continue
        data = _cache.get(v9.MARKETS.get(t["name"]))
        if not data:
            continue
        out, res, _ = v9.resolve(t, data["h1"], now)
        if out:
            t["out"], t["res"] = out, res

    sent = 0
    for name, ticker in v9.MARKETS.items():
        data = _cache.get(ticker)
        if not data:
            continue
        for prof in v9.PROFILES:
            try:
                stage, info = scan(name, data, prof, state, now)
            except Exception as e:
                print("v10 scan", name, prof["id"], "error:", e)
                continue
            funnel[stage] += 1
            if stage not in WATCH_STAGES or not info:
                continue
            if any(t for t in v9.trades(state) if t["name"] == name and t["pid"] == prof["id"] and not t.get("out")):
                continue
            key = f"_v10_w|{name}|{prof['id']}"
            prev = state.get(key)
            if isinstance(prev, dict) and prev.get("sig") == info["sig"] and now - prev.get("ts", 0) < prof["cool"]:
                continue
            if sent < MAX_WATCH_PER_RUN:
                v9.send(watch_msg(stage, info))
                sent += 1
                state["_v10_watch_n"] = state.get("_v10_watch_n", 0) + 1
                state[key] = {"sig": info["sig"], "ts": now}
            if stage in SHADOW_STAGES and not any(
                t for t in shadows
                if t["name"] == name and t["pid"] == prof["id"] and t["sig"] == info["sig"] and not t.get("out")
            ):
                state["_v10_seq"] = state.get("_v10_seq", 0) + 1
                shadows.append({"id": state["_v10_seq"], "name": name, "pid": prof["id"], "short": prof["short"],
                                "sig": info["sig"], "entry": info["entry"], "sl": info["sl"], "tp": info["tp"],
                                "rr": info["rr"], "ts": now, "kind": stage, "out": None, "res": None})
    if len(shadows) > 300:
        del shadows[: len(shadows) - 300]
    state["_v10_funnel"] = dict(funnel)
    if not state.get("_v10"):
        v9.send("\u2705 Signal bot v10 chalu.\nRules wahi strict hain (1:5, sweep + CHoCH + strong OB). "
                "Naya: jab setup lagbhag poora hoga to WATCH alert aayega, aur har hafte report aayegi ki "
                "signal kyun nahi aaye. Lagbhag-poore setups paper-trade mein track honge taaki data bataye "
                "ki rule sahi hai ya zyada tight.")
        state["_v10"] = True
    weekly_report(state, now, Counter(state.get("_v10_funnel", {})))
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


def main():
    v9.main()
    try:
        v10_pass()
    except Exception as e:
        print("v10 pass error:", type(e).__name__, e)


if __name__ == "__main__":
    main()

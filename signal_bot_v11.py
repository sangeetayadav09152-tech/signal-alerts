"""Signal bot v11 = v10 + 3 badlav (user ke kehne pe):

1. R:R ab sirf 1:5+ nahi. Achha setup mile to 1:3 aur 1:2 bhi signal banega, par quality ke hisaab se:
     A+     : R:R 1:5 ya zyada  -> pehle jaise rules (score >= min)
     Achha  : R:R 1:3 se 1:5    -> score >= min + 1.5, bade level ka IDM, aur bade TF ka alignment zaroori
     Strong : R:R 1:2 se 1:3    -> score >= min + 2.5, bade level ka IDM, bade TF alignment, aur FVG bhi zaroori
   Baaki sab rule (HTF bias, sweep/IDM, CHoCH, strong OB + retest, SL/TP) bilkul same.
2. Har signal pe "Quality" line aati hai (A+ / Achha / Strong).
3. MARKET WATCH: har 4 ghante Telegram pe status aata hai. GOLD hamesha upar, 1H/4H/1D/1W har ek ka
   alag: bot kahan ruka hai aur kis cheez ka intezaar hai. Baaki markets ki ek-ek line.
   Isse pata rahega ki bot chal raha hai aur signal kyun nahi aaya.

v11 load na ho to launcher (signal_bot.py) v10 / v9 chala deta hai.
"""
import json
import time

import signal_bot_v9 as v9
import signal_bot_v10 as v10

STATE_FILE = v9.STATE_FILE
GOLD = "GOLD (futures)"
DIGEST_EVERY = 4 * 3600

TIER_TXT = {
    "A": "A+ (R:R 1:5 ya zyada)",
    "B": "Achha (R:R 1:3 se 1:5)",
    "C": "Strong setup, R:R chhota (1:2 se 1:3)",
}


def tier_of(r, state):
    """A / B / C ya None (R:R ke hisaab se setup itna achha nahi)."""
    base = v9.rules(state)["min"]
    f, rr, sc = r["f"], r["rr"], r["score"]
    if rr >= 5:
        return "A"
    if rr >= 3:
        return "B" if (sc >= base + 1.5 and f["major_idm"] and f["htf2"]) else None
    if rr >= 2:
        return "C" if (sc >= base + 2.5 and f["major_idm"] and f["htf2"] and f["fvg"]) else None
    return None


# ---------------------------------------------------------- v9 patch
_orig_find = v9.find_setup


def find_setup(name, data, prof, state, now):
    r = _orig_find(name, data, prof, state, now)
    if not r:
        return None
    t = tier_of(r, state)
    if not t:
        return None
    r["tier"] = t
    return r


v9.find_setup = find_setup

_orig_msg = v9.signal_msg


def signal_msg(r):
    m = _orig_msg(r)
    t = r.get("tier", "A")
    m += "\nQuality: " + TIER_TXT[t]
    if t != "A":
        m += "\nDhyan: R:R chhota hai, isliye risk kam rakho."
    return m


v9.signal_msg = signal_msg

# ---------------------------------------------------------- v10 patch
STATUS = {}  # (market, profile id) -> (stage, info)
_orig_scan = v10.scan


def scan(name, data, prof, state, now):
    stage, info = _orig_scan(name, data, prof, state, now)
    if stage == "SIGNAL":
        # v10 ne signal maana; v11 ka tier check bhi pass hona chahiye
        if not v9.find_setup(name, data, prof, state, now):
            stage = "score_low"
    STATUS[(name, prof["id"])] = (stage, info)
    return stage, info


v10.scan = scan

v10.STAGE_TXT["rr_low"] = "R:R 1:2 se kam tha"
v10.STAGE_TXT["score_low"] = "setup quality is R:R ke hisaab se kam thi"

# ------------------------------------------------------- Market watch
ORDER = ["no_data", "market_closed", "bias_unclear", "no_sweep", "minor_sweep", "no_choch", "no_ob", "ob_weak",
         "no_retest", "up_tf_against", "htf2_needed", "sl_far", "no_target", "rr_low", "score_low", "SIGNAL"]
TF_ORDER = ["H1", "H4", "D1", "W1"]
TF_LABEL = {"H1": "1H", "H4": "4H", "D1": "1D", "W1": "1W"}


def _stage_line(stage, info):
    txt = v10.STAGE_TXT.get(stage, stage)
    if stage == "no_retest" and info:
        p = info["entry"]
        txt += f" (OB zone {v9.fmt(p, info['ob_lo'])} se {v9.fmt(p, info['ob_hi'])}, price {v9.fmt(p, p)})"
    return txt


def _bias_txt(data):
    b = v9.htf_bias(data["d1"]) if len(data.get("d1", [])) >= 24 else None
    return {"BUY": "UP", "SELL": "DOWN"}.get(b, "saaf nahi")


def build_digest(state, now):
    lines = [f"\U0001F552 Market watch | {time.strftime('%d %b %H:%M', time.gmtime(now))} UTC",
             "Signal nahi aaya = bot chal raha hai, setup abhi poora nahi bana."]
    real = [t for t in v9.trades(state) if t["ts"] >= now - 7 * 86400]
    lines.append(f"Pichhle 7 din mein asli signal: {len(real)}")
    names = sorted(v9.MARKETS, key=lambda n: (n != GOLD, list(v9.MARKETS).index(n)))
    for name in names:
        data = v10._cache.get(v9.MARKETS[name])
        if not data or not any((name, p) in STATUS for p in TF_ORDER):
            continue
        price = v9.fmt(data["h1"][-1][4], data["h1"][-1][4]) if data.get("h1") else "?"
        head = f"{name} | {price} | Daily trend: {_bias_txt(data)}"
        if name == GOLD:
            lines += ["", "\U0001F947 " + head]
            for pid in TF_ORDER:
                if (name, pid) in STATUS:
                    st, info = STATUS[(name, pid)]
                    lines.append(f"  {TF_LABEL[pid]}: {_stage_line(st, info)}")
        else:
            got = [(pid, *STATUS[(name, pid)]) for pid in TF_ORDER if (name, pid) in STATUS]
            pid, st, info = max(got, key=lambda g: ORDER.index(g[1]) if g[1] in ORDER else 0)
            lines += ["", head, f"  sabse aage {TF_LABEL[pid]}: {_stage_line(st, info)}"]
    return "\n".join(lines)


def status_pass():
    if not STATUS:
        return
    try:
        with open(STATE_FILE) as f:
            state = json.load(f)
    except Exception as e:
        print("v11: state read error:", e)
        return
    now = int(time.time())
    bucket = now // DIGEST_EVERY
    if state.get("_v11_bucket") == bucket:
        return
    if not state.get("_v11"):
        v9.send("\u2705 Signal bot v11 chalu.\n"
                "1) Ab R:R 1:5 ke saath achha setup mile to 1:3 aur 1:2 bhi aayega (quality line ke saath).\n"
                "2) Har 4 ghante Market watch aayega: Gold hamesha upar, 1H/4H/1D/1W har ek ka status.\n"
                "Baaki saare SMC rules same hain.")
        state["_v11"] = True
    v9.send(build_digest(state, now))
    state["_v11_bucket"] = bucket
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


# Sab patch ban gaye, ab hi R:R seema neeche karo (import beech mein fail ho to v9/v10 pehle jaise strict rahenge)
v9.MIN_RR = 2.0  # asli faisla tier_of() karta hai


def main():
    v10.main()
    try:
        status_pass()
    except Exception as e:
        print("v11 status error:", type(e).__name__, e)


if __name__ == "__main__":
    main()

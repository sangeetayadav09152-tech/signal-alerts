"""Signal bot v18 = v17 + CISD ENTRY, RETEST KE BINA (user ke kehne pe).

PROBLEM (repo dekhne pe): v17 mein CISD sirf CHoCH ki jagah confirmation tha. Uske baad bhi bot ko strong Order Block
aur OB mein RETEST chahiye tha. Isliye CISD ban jaane ke baad bhi signal nahi aata tha. 18 Dec ke baad 0 signal,
bot ke funnel mein bias_unclear / no_retest / no_choch / ob_weak / no_ob ne sab rok diya.

User ne kaha: CISD sabse achha setup hai. CISD ho gaya to retest ki zaroorat nahi, entry wahin se.

v18 KYA KARTA HAI (naya, alag raasta; purana chain jaisa tha waisa hi neeche chalta hai):
  1. Liquidity sweep (IDM) ho chuka ho (pichhle 15 candle mein, setup TF pe).
  2. Sweep ke baad trade ki direction mein CISD (v17.find_cisd: delivery series ki pehli candle ke open ke paar CLOSE).
  3. CISD FRESH ho: 1H pe pichhli 2 candle ke andar, 4H / 1D / 1W pe pichhli 1 candle ke andar. Purana CISD = signal nahi.
  4. ENTRY = abhi ka price (live price mile to wahi, warna last band 1H candle ka close). Koi retest nahi, koi limit nahi.
     Price CISD level se 1 ATR se zyada door nikal gaya ho ya level wapas tut gaya ho to signal nahi (entry chase nahi).
  5. SL = sweep ke extreme ke piche (+ATR buffer, kam se kam 1 ATR). SL 3 ATR se door ho to signal nahi.
  6. TP = agli bade level ki liquidity (PDH/PDL, PWH/PWL, session, EQH/EQL, HTF swing) se thoda pehle.
  7. Quality:
       - Daily (setup ke upar wala) bias trade ki direction mein ho: R:R 1:2 ya zyada.
       - Bias saaf na ho (range): sirf BADE level ka sweep aur R:R 1:3 ya zyada.
       - Bias trade ke ULTA ho: signal nahi.
       - Usse bada TF (up) ulta ho: signal nahi.
  8. Telegram pe sirf: pair, direction, Entry, SL, TP (TF / quality / reason kuch nahi).
  9. Har run mein diagnosis state.json ke _v18_funnel mein (kahan ruka: no_sweep / no_cisd / cisd_old ...).
Baaki sab (learning, journal, TP / SL / BE track, v16 ka LIMIT near-price logic) pehle jaisa. Pehle CISD raasta dekha jata
hai; wo na bane to purana chain (OB + retest / LIMIT) chalta hai.

v18 load na ho to launcher v17 chala deta hai.
"""
import time

import signal_bot_v9 as v9
import signal_bot_v16 as v16
import signal_bot_v17 as v17

FRESH = {"H1": 2, "H4": 1, "D1": 1, "W1": 1}  # CISD candle itni candle se purani na ho
MAX_CHASE_ATR = 1.0   # price CISD level se is se zyada door nikal gaya = entry chhoot gayi
MAX_SL_ATR = 3.0
RR_ALIGNED = 2.0      # Daily bias trade ki direction mein
RR_UNCLEAR = 3.0      # bias saaf nahi: bada sweep + zyada R:R
LIVE_MAX_AGE = 1800   # live price sirf asli (abhi ke) run mein; backtest mein nahi
LIVE_SANE_ATR = 3.0   # live price last candle ke close se itna hi door ho (galat data se bachne ke liye)

STAGES = ["no_data", "market_closed", "bias_against", "no_sweep", "minor_sweep", "no_cisd", "cisd_old",
          "price_moved", "bad_up_tf", "sl_far", "no_target", "rr_low", "SIGNAL"]


def signal_msg(r):
    """Telegram signal: sirf pair, direction, Entry, SL, TP (user ke kehne pe, aur kuch nahi).
    Limit setup ke liye title mein " LIMIT |" rehta hai (v16 ka near-price filter isi se pehchanta hai)."""
    p = r["entry"]
    icon = "\U0001F7E2" if r["sig"] == "BUY" else "\U0001F534"
    kind = r["sig"] + (" LIMIT" if r.get("pending") else "")
    return "\n".join([
        f"{icon} {kind} | {r['name'].split(' (')[0]}",
        f"Entry: {v9.fmt(p, p)}",
        f"SL: {v9.fmt(p, r['sl'])}",
        f"TP: {v9.fmt(p, r['tp'])}",
    ])


v9.signal_msg = signal_msg  # v14 ke message (TF + quality wali line) ki jagah


def _live_price(name, now, ref, a):
    """Abhi ke run mein live 5-minute price (v16 ka fetch). Fail / galat ho to None."""
    if abs(time.time() - now) > LIVE_MAX_AGE:
        return None
    try:
        rows = v16._fetch_live(name)
        if rows:
            p = rows[-1][4]
            if p and abs(p - ref) <= LIVE_SANE_ATR * a:
                return p
    except Exception as e:
        print("v18 live price error:", name, type(e).__name__, str(e)[:80])
    return None


def _scan_dir(d, name, data, prof, state, now):
    """Ek direction ke liye (stage, record). record sirf stage == SIGNAL pe."""
    hi_rows, mid, h1 = data[prof["hi"]], data[prof["mid"]], data["h1"]
    bias = v9.htf_bias(hi_rows)
    if bias and bias != d:
        return "bias_against", None
    aligned = bias == d
    rl = v9.rules(state)
    w = v9.weights(state)
    a = v9.atr(mid)
    n = len(mid)
    buy = d == "BUY"
    kl = v9.key_levels(mid, hi_rows, prof["mid_secs"], now)
    highs, lows = v9.liq_pools(mid, hi_rows, a, kl)

    sw = v9.find_sweep(mid, d, lows if buy else highs)
    if not sw:
        return "no_sweep", None
    if (rl["major"] or not aligned) and not sw["major"]:
        return "minor_sweep", None
    cis = v17.find_cisd(mid, d, sw["idx"])
    if not cis:
        return "no_cisd", None
    if n - 1 - cis["idx"] > FRESH.get(prof["id"], 1):
        return "cisd_old", None

    level = cis["level"]
    price = _live_price(name, now, h1[-1][4], a) or h1[-1][4]
    if ((price <= level) if buy else (price >= level)) or abs(price - level) > MAX_CHASE_ATR * a:
        return "price_moved", None

    up_b = v9.htf_bias(data[prof["up"]]) if prof["up"] and len(data[prof["up"]]) >= 24 else None
    htf2 = (up_b == d) if prof["up"] else True
    if up_b and up_b != d:
        return "bad_up_tf", None
    if rl["htf2"] and not htf2:
        return "bad_up_tf", None

    sl_d = max(abs(price - (sw["extreme"] - rl["buf"] * a if buy else sw["extreme"] + rl["buf"] * a)), 1.0 * a)
    if sl_d > MAX_SL_ATR * a:
        return "sl_far", None
    sl = price - sl_d if buy else price + sl_d
    if buy:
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
    if rr < (RR_ALIGNED if aligned else RR_UNCLEAR):
        return "rr_low", None

    hi_ = max(r[2] for r in mid[-60:])
    lo_ = min(r[3] for r in mid[-60:])
    pos = (price - lo_) / (hi_ - lo_) if hi_ > lo_ else 0.5
    feat = {
        "major_idm": bool(sw["major"]), "htf2": bool(htf2),
        "deep_pd": (pos <= 0.35) if buy else (pos >= 0.65),
        "fvg": False, "bias_mid": v9.structure_bias(mid) == d, "rr_high": rr >= 7,
    }
    score = sum(w[k] for k, v in feat.items() if v)
    why = f"{sw['name']} sweep + CISD (entry bina retest)"
    why += f", {v9.TF_NAME[prof['hi']]} trend {'up' if buy else 'down'}" if aligned else ", range mein bada sweep"
    return "SIGNAL", {
        "name": name, "pid": prof["id"], "short": prof["short"], "sig": d, "entry": price, "sl": sl, "tp": tp,
        "rr": round(rr, 2), "score": score, "f": feat, "why_txt": why, "mid_secs": prof["mid_secs"],
        "atr_ratio": round(sl_d / a, 2), "setup": "CISD", "tier": "CISD",
        "idm": sw["name"] + (" (major)" if sw["major"] else " (swing)"), "cool": prof["cool"], "cisd": level,
    }


def cisd_scan(name, data, prof, state, now):
    """(stage, record). Dono direction dekhta hai; signal ho to behtar R:R wala, warna sabse aage ka stage."""
    hi_rows, mid, h1 = data[prof["hi"]], data[prof["mid"]], data["h1"]
    if len(hi_rows) < 24 or len(mid) < 60 or len(h1) < 10:
        return "no_data", None
    if now - (h1[-1][0] + 3600) > 8 * 3600:
        return "market_closed", None
    best_stage, best = "bias_against", None
    for d in ("BUY", "SELL"):
        stage, rec = _scan_dir(d, name, data, prof, state, now)
        if rec and (best is None or rec["rr"] > best["rr"]):
            best_stage, best = "SIGNAL", rec
        elif not best and STAGES.index(stage) > STAGES.index(best_stage):
            best_stage = stage
    return best_stage, best


def _count(state, stage):
    try:
        f = state.setdefault("_v18_funnel", {})
        f[stage] = f.get(stage, 0) + 1
    except Exception:
        pass


_prev_find = v9.find_setup  # v17 -> v16 ... v9 ka poora chain (OB + retest / LIMIT)


def find_setup(name, data, prof, state, now):
    try:
        stage, r = cisd_scan(name, data, prof, state, now)
    except Exception as e:  # CISD raasta toote to purana chain chalta rahe
        print("v18 cisd_scan error:", name, prof["id"], type(e).__name__, e)
        stage, r = "error", None
    _count(state, stage)
    if r:
        return r
    return _prev_find(name, data, prof, state, now)


v9.find_setup = find_setup


def main():
    v17.main()


if __name__ == "__main__":
    main()

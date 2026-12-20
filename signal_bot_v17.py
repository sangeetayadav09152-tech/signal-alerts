"""Signal bot v17 = v16 + CISD (user ke kehne pe).

User ne kaha: entry mein MMS / CHoCH ke saath CISD bhi lagao, CISD se trade sahi aata hai.

CISD = Change in State of Delivery. BUY ke liye: neeche ki taraf "delivery" wali lagataar bearish (down-close)
candles ki series, phir sell-side liquidity sweep, phir koi candle us series ki PEHLI candle ke OPEN ke upar CLOSE
kare = delivery bearish se bullish ho gayi. SELL ke liye bilkul ulta (bullish series, close uske open ke neeche).

v17 KYA KARTA HAI:
  Setup ke saare purane rule same (HTF bias, sweep/IDM, structure break, strong OB, SL/TP, R:R tier, LIMIT-near logic).
  Bas ek aur shart: sweep ke BAAD trade ki direction mein CISD bhi hona chahiye. Nahi hua to signal nahi.
  Ye normal signal aur LIMIT signal dono pe lagta hai. Telegram message wahi saaf (Entry / SL / TP) rehta hai.
  state.json ke trade record mein cisd level save hota hai, aur funnel mein "no_cisd" alag gina jata hai.
CISD_REQUIRED = False kar do to CISD sirf record hoga, signal nahi rukega.

v17 load na ho to launcher v16 chala deta hai.
"""
import signal_bot_v9 as v9
import signal_bot_v16 as v16

CISD_REQUIRED = True
MAX_RUN = 5   # delivery series ki zyada se zyada itni candle (warna level bahut door ho jata hai)
SKIP = 2      # sweep candle bearish/bullish na ho to itni candle peeche tak series dhoondho

_REJECT = {}  # (market, profile id) -> now, jab CISD na hone se setup roka gaya


def find_cisd(rows, d, sweep_idx):
    """{'idx', 'level'} ya None. Sweep ke baad (sweep candle bhi) trade ki direction mein CISD."""
    n = len(rows)
    if sweep_idx is None or n < 3 or not (0 <= sweep_idx < n):
        return None
    buy = d == "BUY"

    def delivery(r):  # BUY setup mein delivery = neeche band hoti candle; SELL mein upar band hoti candle
        return (r[4] < r[1]) if buy else (r[4] > r[1])

    end, skipped = sweep_idx, 0
    while end >= 0 and not delivery(rows[end]):
        end -= 1
        skipped += 1
        if skipped > SKIP:
            return None
    if end < 0:
        return None
    start = end
    while start - 1 >= 0 and delivery(rows[start - 1]) and end - (start - 1) < MAX_RUN:
        start -= 1
    level = rows[start][1]  # series ki pehli candle ka open
    for m in range(max(end + 1, sweep_idx), n):
        c = rows[m][4]
        if (c > level) if buy else (c < level):
            return {"idx": m, "level": level}
    return None


def _cisd_for(data, prof, d, now):
    hi_rows, mid = data[prof["hi"]], data[prof["mid"]]
    a = v9.atr(mid)
    kl = v9.key_levels(mid, hi_rows, prof["mid_secs"], now)
    highs, lows = v9.liq_pools(mid, hi_rows, a, kl)
    sw = v9.find_sweep(mid, d, lows if d == "BUY" else highs)  # v9.find_setup wala hi sweep
    if not sw:
        return None
    return find_cisd(mid, d, sw["idx"])


_prev_find = v9.find_setup  # v9 / v11 / v12 ka poora chain (normal + LIMIT setup)


def find_setup(name, data, prof, state, now):
    r = _prev_find(name, data, prof, state, now)
    if not r:
        return None
    try:
        c = _cisd_for(data, prof, r["sig"], now)
    except Exception as e:  # check toote to signal na rukey (error log mein dikhega)
        print("v17 cisd error:", name, prof["id"], type(e).__name__, e)
        return r
    if not c:
        if CISD_REQUIRED:
            _REJECT[(name, prof["id"])] = now
            print("v17: CISD nahi, setup roka:", name, prof["id"], r["sig"])
            return None
        return r
    r["cisd"] = c["level"]
    return r


v9.find_setup = find_setup

try:  # funnel (state.json) mein CISD se ruke setups alag dikhen
    import signal_bot_v10 as v10

    v10.STAGE_TXT["no_cisd"] = "sweep ke baad CISD nahi aaya"
    _prev_scan = v10.scan

    def scan(name, data, prof, state, now):
        stage, info = _prev_scan(name, data, prof, state, now)
        if stage == "score_low" and _REJECT.get((name, prof["id"])) == now:
            stage = "no_cisd"
        return stage, info

    v10.scan = scan
except Exception as e:
    print("v17 funnel patch error:", type(e).__name__, e)


def main():
    v16.main()


if __name__ == "__main__":
    main()

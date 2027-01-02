"""Launcher: workflow `python signal_bot.py` chalata hai.

Ab ye v18 (v17 + CISD ENTRY bina retest: sweep ke baad fresh CISD = seedha entry) chalata hai. v18 load na ho to v17
(v16 + CISD sweep ke baad confirmation), phir v16 (v14 + LIMIT signal sirf tab jab price entry ke paas aaye), phir v14
(v13 + saaf Telegram signal message: sirf Entry / SL / TP).
Backtest: repo mein backtest14_request.txt naya ho to backtest_gate us run mein backtest14 chalata hai
(request text mein "v18" likha ho to v18 ke rules pe, warna purane live rules pe).
v14 load na ho to v13 (v12 + FIX: sweep ke baad structure break CHoCH ya BOS dono maane jate hain), phir
v12 (v11 + LIMIT order signals), phir v11 (v10 + 1:3/1:2 achhe setups + har 4 ghante Market watch),
phir v10 (v9 strict SMC + diagnosis + WATCH alerts + paper-trade), wo bhi na ho to seedha v9, taaki bot band na ho.
Bot ke baad manager.py chalta hai (Telegram commands: status / report / auto band / auto chalu).
abc_record.py setup A/B/C ka test record state.json mein rakhta hai (Telegram / order pe koi asar nahi).
setup_d.py (trend pullback 4H, "_d") aur setup_e.py (NR7 breakout, "_e") sirf test record hain (Telegram / order nahi).
setup_scan.py (market scanner: forex, Gold, crypto, US stocks, "_scan") bhi sirf test record hai.
setup_scan2.py (wahi scanner, trend sirf Daily, "_scan2") bhi sirf test record hai.

TIMEFRAME NIYAM (user ke): trade sirf Weekly, Daily, 4H aur 1H pe.
  - 1H se neeche koi analysis / signal nahi.
  - Monthly pe TRADE nahi, par Monthly DEKHNA zaroori hai: bias / alignment ke liye
    (Weekly ka bias Monthly se, Daily ke saath Monthly ka alignment, PMH/PML level).
  - Top-down: Monthly (bada trend) -> Weekly -> Daily (bias + levels) -> 4H (setup) -> 1H (entry).

SESSION LIQUIDITY (user ke): Asia, London, New York ka High/Low bhi liquidity pool hai.
  - Jab ye level sweep hoga (wick paar + wapas andar close), uske baad CHoCH + strong OB + R:R mile
    to usi ka entry aayega. Baaki saare strict rules same.
  - Ye levels sirf 1H aur 4H setup ke liye (UTC: Asia 00-07, London 07-13, New York 13-21).
  - Ye levels TP target ke liye bhi kaam aate hain.
Ye patch v9, v10, v11, v12, v13, v14, v16, v17 aur v18 sabpe lagta hai (v10/v11/v12/v13/v14/v16/v17/v18 import hone se pehle), isliye fallback mein bhi yahi niyam chalenge.
"""
import signal_bot_v9 as v9

v9.PROFILES = [
    # hi = bias wala TF, mid = setup + OB wala TF, up = usse bada TF (ulta nahi hona chahiye)
    {"id": "H1", "short": "1H", "hi": "d1", "mid": "h1", "up": "w1", "mid_secs": 3600, "cool": 12 * 3600},
    {"id": "H4", "short": "4H", "hi": "d1", "mid": "h4", "up": "w1", "mid_secs": 14400, "cool": 2 * 86400},
    {"id": "D1", "short": "1D", "hi": "w1", "mid": "d1", "up": "m1", "mid_secs": 86400, "cool": 5 * 86400},
    {"id": "W1", "short": "1W", "hi": "m1", "mid": "w1", "up": None, "mid_secs": 7 * 86400, "cool": 14 * 86400},
]
v9.TF_NAME = {"h1": "1H", "h4": "4H", "d1": "Daily", "w1": "Weekly", "m1": "Monthly"}

# UTC ghante: (start, end)
SESSIONS = {"Asia": (0, 7), "London": (7, 13), "NY": (13, 21)}


def _load_with_monthly(ticker):
    h1 = v9.fetch(ticker, "1h", "3mo")
    data = {
        "h1": h1,
        "h4": v9.resample_4h(h1),
        "d1": v9.fetch(ticker, "1d", "2y"),
        "w1": v9.fetch(ticker, "1wk", "5y"),
    }
    try:  # Monthly sirf bias / alignment ke liye (us pe trade nahi)
        data["m1"] = v9.fetch(ticker, "1mo", "10y")
    except Exception as e:
        print(ticker, "monthly data error:", e)
        data["m1"] = []
    return data


v9.load = _load_with_monthly


def _session_levels(mid, now_ts):
    """Har session ka sabse haal ka POORA ho chuka High/Low. Keys: AsiaH, AsiaL, LondonH, LondonL, NYH, NYL."""
    out = {}
    today = now_ts // 86400
    for nm, (sh, eh) in SESSIONS.items():
        for back in range(0, 4):
            day = today - back
            s, e = day * 86400 + sh * 3600, day * 86400 + eh * 3600
            if e > now_ts:  # session abhi chal raha hai ya aaya nahi
                continue
            rows = [r for r in mid if s <= r[0] < e]
            if rows:
                out[nm + "H"] = max(r[2] for r in rows)
                out[nm + "L"] = min(r[3] for r in rows)
                break
    return out


_orig_key_levels = v9.key_levels


def _key_levels_custom(mid, hi, mid_secs, now_ts):
    out = _orig_key_levels(mid, hi, mid_secs, now_ts)  # PDH/PDL, PWH/PWL, weekly setup pe PMH/PML
    if mid_secs <= 14400:  # 1H / 4H: session liquidity bhi
        out.update(_session_levels(mid, now_ts))
    return out


v9.key_levels = _key_levels_custom

if __name__ == "__main__":
    try:  # backtest maanga gaya ho to is run mein sirf backtest (baaki 15-min run bot chalate hain)
        import backtest_gate
        if backtest_gate.run_if_requested():
            raise SystemExit(0)
    except SystemExit:
        raise
    except Exception as e:
        print("backtest gate error:", type(e).__name__, e)
    bot = v9
    for modname in ("signal_bot_v18", "signal_bot_v17", "signal_bot_v16", "signal_bot_v14", "signal_bot_v13", "signal_bot_v12", "signal_bot_v11", "signal_bot_v10"):
        try:
            bot = __import__(modname)
            break
        except Exception as e:
            print(modname, "load error, agla fallback:", type(e).__name__, e)
    try:  # A/B/C test record fail ho to bhi bot chale
        import abc_record
        abc_record.install(v9)
    except Exception as e:
        print("abc record error:", type(e).__name__, e)
    bot.main()
    for modname in ("setup_d", "setup_e", "setup_scan", "setup_scan2"):  # test record fail ho to bhi bot ka run na tute
        try:
            __import__(modname).main(v9)
        except Exception as e:
            print(modname, "error:", type(e).__name__, e)
    try:  # manager fail ho to bhi bot ka run na tute
        import manager
        manager.main(v9.send)
    except Exception as e:
        print("manager error:", type(e).__name__)  # message nahi chhapte: usme token wala URL ho sakta hai

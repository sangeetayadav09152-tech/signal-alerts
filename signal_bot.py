"""Launcher: workflow `python signal_bot.py` chalata hai.

Ab ye v10 (v9 strict SMC + diagnosis + WATCH alerts + paper-trade seekhna) chalata hai.
Agar v10 load hone mein kuch bhi fail ho to seedha v9 chalega, taaki bot band na ho.

TIMEFRAME NIYAM (user ke): sirf Weekly, Daily, 4H aur 1H.
  - 1H se neeche koi analysis / signal nahi.
  - Monthly bilkul nahi (na signal, na bias, na data).
  - Top-down: Weekly (bada trend) -> Daily (bias + levels) -> 4H (setup) -> 1H (entry).
Ye patch v9 aur v10 dono pe lagta hai (v10 import hone se pehle), isliye fallback mein bhi yahi niyam chalenge.
"""
import signal_bot_v9 as v9

v9.PROFILES = [
    # hi = bias wala TF, mid = setup + OB wala TF, up = usse bada TF (ulta nahi hona chahiye)
    {"id": "H1", "short": "1H", "hi": "d1", "mid": "h1", "up": "w1", "mid_secs": 3600, "cool": 12 * 3600},
    {"id": "H4", "short": "4H", "hi": "d1", "mid": "h4", "up": "w1", "mid_secs": 14400, "cool": 2 * 86400},
    {"id": "D1", "short": "1D", "hi": "w1", "mid": "d1", "up": None, "mid_secs": 86400, "cool": 5 * 86400},
    {"id": "W1", "short": "1W", "hi": "w1", "mid": "w1", "up": None, "mid_secs": 7 * 86400, "cool": 14 * 86400},
]
v9.TF_NAME = {"h1": "1H", "h4": "4H", "d1": "Daily", "w1": "Weekly"}


def _load_no_monthly(ticker):
    h1 = v9.fetch(ticker, "1h", "3mo")
    return {
        "h1": h1,
        "h4": v9.resample_4h(h1),
        "d1": v9.fetch(ticker, "1d", "2y"),
        "w1": v9.fetch(ticker, "1wk", "5y"),
    }


v9.load = _load_no_monthly

_orig_key_levels = v9.key_levels


def _key_levels_no_monthly(mid, hi, mid_secs, now_ts):
    out = _orig_key_levels(mid, hi, mid_secs, now_ts)
    if mid_secs >= 7 * 86400:  # weekly setup: monthly high/low nahi, pichhle hafte ka high/low
        out = {("PWH" if k == "PMH" else "PWL" if k == "PML" else k): v for k, v in out.items()}
    return out


v9.key_levels = _key_levels_no_monthly

if __name__ == "__main__":
    try:
        import signal_bot_v10 as bot
    except Exception as e:
        print("v10 load error, v9 chal raha hai:", type(e).__name__, e)
        bot = v9
    bot.main()

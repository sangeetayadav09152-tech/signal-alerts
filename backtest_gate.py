"""Backtest gate: signal_bot.py (launcher) bot chalane se pehle yahan dekhta hai ki backtest maanga gaya hai ya nahi.

Backtest tab chalta hai jab repo mein backtest14_request.txt ho aur uska text backtest14_started.txt se alag ho.
Shuru karte hi marker commit + push hota hai, taaki har 15 minute wale dusre run dobara backtest na chalayein.
Backtest chalne wale run mein bot ka normal scan nahi hota (baaki 15-minute wale run bot chalate rehte hain).
Request text "hourly..." ho to backtest_hourly chalta hai (result backtest_hourly_result.txt).
Request text mein "v18" ho to backtest v18 ke rules (CISD entry bina retest + purana chain) pe chalta hai,
warna purane live rules (v13 chain) pe. v18 wale result mein alag se CISD entry ke numbers bhi aate hain.
Result: backtest14_result.txt (repo mein commit). Telegram pe kuch nahi. Koi bhi dikkat aaye to bot normal chalta hai.
"""
import os
import subprocess
import sys
import traceback

REQ = "backtest14_request.txt"
STARTED = "backtest14_started.txt"
RESULT = "backtest14_result.txt"
HOURLY = "backtest_hourly_result.txt"


def _git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True)


def _commit_push(paths, msg):
    _git("config", "user.name", "signal-bot")
    _git("config", "user.email", "bot@users.noreply.github.com")
    _git("add", *paths)
    if _git("diff", "--cached", "--quiet").returncode == 0:
        return True
    c = _git("commit", "-m", msg)
    if c.returncode != 0:
        print("git commit fail:", c.stderr[:200])
        return False
    _git("pull", "--rebase")
    p = _git("push")
    if p.returncode != 0:
        print("git push fail:", p.stderr[:200])
        return False
    return True


def _patch_v18(bt):
    """backtest14 ka summary v18 ke liye: header theek + CISD entry ke alag numbers (TF-wise aur market-wise)."""
    orig = bt.summarize

    try:
        import backtest_split
        backtest_split.install(bt)
    except Exception as e:
        print("split test error:", type(e).__name__, e)

    def summarize(results, smoke):
        text = orig(results, smoke).replace("live v13 rules", "live v18 rules (CISD entry + purana chain)")
        allt = [t for r in results.values() for t in r["trades"]]
        cis = [t for t in allt if t["tier"] == "CISD"]
        old = [t for t in allt if t["tier"] != "CISD"]
        L = ["", "--- CISD ENTRY (bina retest) alag se ---",
             "Bot jaisa: " + bt.line(cis, "live_r"),
             "Aadha profit 1.5R pe: " + bt.line(cis, "half_r"),
             "Purana chain (OB + retest): " + bt.line(old, "live_r"), "", "CISD timeframe-wise:"]
        for pid in ("H1", "H4", "D1", "W1"):
            L.append(f"{pid}: " + bt.line([t for t in cis if t["pid"] == pid], "live_r"))
        L += ["", "CISD market-wise:"]
        for nm in results:
            L.append(f"{nm.split(' (')[0]}: " + bt.line([t for t in cis if t["name"] == nm], "live_r"))
        extra = ""
        try:
            import backtest_split
            extra = backtest_split.section(bt.line, allt)
        except Exception as e:
            print("split test error:", type(e).__name__, e)
        return text + "\n" + "\n".join(L) + extra

    bt.summarize = summarize


def run_if_requested():
    """True = backtest chala (bot ka normal scan is run mein nahi chalega). False = normal bot chalao."""
    if not os.path.exists(REQ):
        return False
    token = open(REQ).read().strip()
    started = open(STARTED).read().strip() if os.path.exists(STARTED) else ""
    if not token or token == started:
        return False
    with open(STARTED, "w") as f:
        f.write(token + "\n")
    if not _commit_push([STARTED], "backtest14 started"):
        print("backtest marker push nahi hua, backtest skip, bot normal chalega")
        try:
            os.remove(STARTED)
        except OSError:
            pass
        return False
    if token.lower().startswith("hourly"):
        try:
            import backtest_hourly
            backtest_hourly.main(HOURLY)
        except Exception:
            err = traceback.format_exc()
            print(err)
            with open(HOURLY, "w", encoding="utf-8") as f:
                f.write("BACKTEST ERROR\n" + err[-1500:] + "\n")
        _commit_push([HOURLY], "hourly backtest result")
        return True
    main_mod = sys.modules.get("__main__")
    if main_mod is not None:
        sys.modules.setdefault("signal_bot", main_mod)  # launcher dobara import na ho
    try:
        use_v18 = "v18" in token.lower()
        if use_v18:
            import signal_bot_v18  # noqa: F401  v18 (aur v17..v10 chain) ke patch lag jate hain
        import backtest14
        if use_v18:
            _patch_v18(backtest14)
        backtest14.v9.send = lambda text: None  # sirf is backtest run mein: Telegram pe result nahi
        backtest14.main()
    except Exception:
        err = traceback.format_exc()
        print(err)
        with open(RESULT, "w", encoding="utf-8") as f:
            f.write("BACKTEST ERROR\n" + err[-1500:] + "\n")
    _commit_push([RESULT], "backtest14 result")
    return True

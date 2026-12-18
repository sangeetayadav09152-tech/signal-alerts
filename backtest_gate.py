"""Backtest gate: signal_bot.py (launcher) bot chalane se pehle yahan dekhta hai ki backtest maanga gaya hai ya nahi.

Backtest tab chalta hai jab repo mein backtest14_request.txt ho aur uska text backtest14_started.txt se alag ho.
Shuru karte hi marker commit + push hota hai, taaki har 15 minute wale dusre run dobara backtest na chalayein.
Backtest chalne wale run mein bot ka normal scan nahi hota (baaki 15-minute wale run bot chalate rehte hain).
Result: Telegram + backtest14_result.txt (repo mein commit). Koi bhi dikkat aaye to bot normal chalta hai.
"""
import os
import subprocess
import sys
import traceback

REQ = "backtest14_request.txt"
STARTED = "backtest14_started.txt"
RESULT = "backtest14_result.txt"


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
    main_mod = sys.modules.get("__main__")
    if main_mod is not None:
        sys.modules.setdefault("signal_bot", main_mod)  # launcher dobara import na ho
    try:
        import backtest14
        backtest14.main()
    except Exception:
        err = traceback.format_exc()
        print(err)
        with open(RESULT, "w", encoding="utf-8") as f:
            f.write("BACKTEST ERROR\n" + err[-1500:] + "\n")
    _commit_push([RESULT], "backtest14 result")
    return True

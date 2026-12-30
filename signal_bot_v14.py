"""Signal bot v14 = v13 + SAAF Telegram message (user ke kehne pe).

User ne kaha: Telegram pe bakwas nahi, sirf Entry / SL / TP, poore number ke saath, aur kuch nahi.

v14 KYA KARTA HAI (message badalta hai, trading rules v13 wale):
  1. Signal message ab sirf 4 line:
        🔴 SELL LIMIT | GOLD | 4H | A+
        Entry: 6089.40
        SL: 6104.20
        TP: 6045.00
     (LIMIT tab likha aata hai jab order zone ke edge pe lagana hai.) Last mein quality: A+ / B / C.
  2. "SL hit" message se lambi "Wajah" line hata di (wajah state.json / journal.csv mein ab bhi seve hoti hai).
  3. Ye saare message ab Telegram pe nahi aate: "Signal bot vXX chalu" announcement, "Bot ne result se seekha",
     WATCH alert, har 4 ghante ka Market watch, weekly / 30-din report.
     Bot ka seekhna, paper-trade tracking aur journal.csv / state.json pehle jaisa chalta rehta hai, bas message band.
Telegram pe sirf: signal (Entry/SL/TP), TP hit, SL hit, BE, LIMIT fill / cancel.
  4. (30 Dec, user ke kehne pe) Pair pe trade khula ho tab bhi naya signal aata hai. Sirf wahi setup
     (same pair + TF + direction) cool time ke andar dobara nahi aata.

v14 load na ho to launcher (signal_bot.py) v13 / v12 / v11 / v10 / v9 chala deta hai.
"""
import inspect
import re

import signal_bot_v9 as v9
import signal_bot_v13 as v13

TIER_LABEL = {"A": "A+", "B": "B", "C": "C"}
DROP_PREFIX = (
    "\u2705 Signal bot v",        # "bot vXX chalu" announcement
    "\U0001F9E0",                 # "Bot ne result se seekha"
    "\U0001F440 WATCH",           # WATCH alert
    "\U0001F552 Market watch",    # har 4 ghante ka Market watch
    "\U0001F4CA Hafte ka report", # v10 weekly report
    "\U0001F4DA Pichhle 30 din",  # v9 30-din report
)


def _pair(name):
    return name.split(" (")[0]  # "GOLD (futures)" -> "GOLD"


def signal_msg(r):
    p = r["entry"]
    icon = "\U0001F7E2" if r["sig"] == "BUY" else "\U0001F534"
    kind = r["sig"] + (" LIMIT" if r.get("pending") else "")
    tier = TIER_LABEL.get(r.get("tier", "A"), "A+")
    return "\n".join([
        f"{icon} {kind} | {_pair(r['name'])} | {r['short']} | {tier}",
        f"Entry: {v9.fmt(p, p)}",
        f"SL: {v9.fmt(p, r['sl'])}",
        f"TP: {v9.fmt(p, r['tp'])}",
    ])


v9.signal_msg = signal_msg  # v9.main har baar module ka signal_msg dhoondhta hai, to ye v11/v12 ke patch ko bhi dhak deta hai

_orig_send = v9.send


def send(text):
    try:
        if text.startswith(DROP_PREFIX):
            print("v14: Telegram pe nahi bheja:", text.split("\n")[0][:60])
            return
        text = re.sub(r"\nWajah:[^\n]*", "", text)
    except Exception as e:  # filter fail ho to message jaisa hai waisa jaye
        print("v14 send filter error:", type(e).__name__, e)
    return _orig_send(text)


v9.send = send


def allow_more_trades(mod):
    """v9.main ka "khula trade hai to naya signal nahi" rule badlo."""
    old = 'if t["name"] == name and t["pid"] == prof["id"] and not t.get("out")):'
    new = ('if t["name"] == name and t["pid"] == prof["id"] and not t.get("out")\n'
           '                   and t["sig"] == r["sig"] and now - t["ts"] < prof["cool"]):')
    try:
        src = inspect.getsource(mod.main)
        if src.count(old) != 1:
            print("v14: open-trade line nahi mili, purana rule chalu")
            return False
        exec(compile(src.replace(old, new), mod.__file__, "exec"), mod.__dict__)
        return True
    except Exception as e:
        print("v14 patch error:", type(e).__name__, e)
        return False


allow_more_trades(v9)


def main():
    v13.main()


if __name__ == "__main__":
    main()

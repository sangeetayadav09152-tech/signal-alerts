"""Signal bot v13 = v12 + ek bada FIX (signal kyun nahi aa rahe the).

PROBLEM (state.json ke funnel se saabit): 7 din mein bot ke checks ka sabse bada hissa "sweep ke baad CHoCH nahi aaya"
pe ruka (1030 checks; baaki sab rukawat se kaafi zyada). Wajah bot ki ek galti thi:
  Bot structure ko "CHoCH" tabhi maanta tha jab bade-chhote trend ka label pehle ulta ho chuka ho.
  Real SMC mein sabse common setup ye hai: downtrend mein price upar ki liquidity (buy-side) sweep karta hai
  (wick upar, close wapas andar), phir neeche ke swing low ko close se tod deta hai. Bot is break ko "BOS" label
  deta tha (kyunki trend pehle se SELL tha) aur CHoCH ki shart mein reject kar deta tha. Ye bilkul sahi setup tha
  jo hamesha miss ho jaata tha.

v13 KYA KARTA HAI:
  Sweep (IDM) ke BAAD trade ki direction mein koi bhi structure break (CHoCH ya BOS, swing ke paar CLOSE) ab
  confirmation maana jayega. Baaki SAARE rule bilkul same: HTF bias, major/valid sweep, strong OB, usse bade TF ka
  ulta na hona, SL/TP, R:R aur quality tier (A+ / Achha / Strong), limit-order logic.
  Sweep ke pehle ka break ginta nahi (check `e[0] >= sweep idx` pehle se hai).

v13 load na ho to launcher (signal_bot.py) v12 / v11 / v10 / v9 chala deta hai.
"""
import json

import signal_bot_v9 as v9
import signal_bot_v12 as v12

STATE_FILE = v9.STATE_FILE
_orig_events = v9.structure_events


def structure_events(rows, n=3):
    """Pehle jaisa hi, bas BOS bhi 'CHoCH' label pe aata hai (sweep ke baad ka structure break = confirmation)."""
    return [(j, "CHoCH", d) for j, _kind, d in _orig_events(rows, n)]


v9.structure_events = structure_events  # v9.find_setup, v10.scan, v12.limit_setup sab isi ko dhoondhte hain


def announce():
    try:
        with open(STATE_FILE) as f:
            state = json.load(f)
    except Exception as e:
        print("v13: state read error:", e)
        return
    if state.get("_v13"):
        return
    v9.send("\u2705 Signal bot v13 chalu.\n"
            "Bug fix: bot sweep ke baad sirf 'CHoCH' dhoondhta tha, aur downtrend mein sweep ke baad jo normal "
            "structure break aata hai (BOS) use reject kar deta tha. Isliye 7 din mein 0 signal. "
            "Ab sweep ke baad trade ki direction mein structure break (CHoCH ya BOS) maana jayega.\n"
            "Baaki saare quality rule same hain: HTF trend, sweep/IDM, strong OB, bada TF ulta nahi, "
            "R:R (A+ / Achha / Strong), SL/TP.")
    state["_v13"] = True
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


def main():
    v12.main()
    try:
        announce()
    except Exception as e:
        print("v13 announce error:", type(e).__name__, e)


if __name__ == "__main__":
    main()

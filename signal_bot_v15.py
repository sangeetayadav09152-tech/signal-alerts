"""Signal bot v15 = v14 - ADVANCE LIMIT ORDER signals (user ke kehne pe).

User ne kaha: signal tab do jab price us zone pe WAPAS aaye, pehle se door ka limit order mat do.
Pichhla (v12) limit signal Gold pe zone se door entry deta tha, price wahan wapas aaya hi nahi -> trade mila hi nahi.

v15 KYA KARTA HAI:
  1. v12 ke LIMIT signal band: ab signal tabhi aata hai jab setup poora ho (sweep + CHoCH + strong OB, R:R, quality)
     AUR price OB zone ke andar / paas aa chuka ho (v9 ka normal entry). Entry = us waqt ka price.
  2. Purane pending limit order (jo fill nahi hue) chup-chaap cancel ho jate hain, result mein nahi ginte.
Baaki sab v14 jaisa: saaf Telegram message, seekhna, SL/TP/BE tracking.

v15 load na ho to launcher v14 / v13 / ... chala deta hai.
"""
import signal_bot_v9 as v9
import signal_bot_v12 as v12
import signal_bot_v14 as v14


def _no_limit_setup(*args, **kwargs):
    return None


def _cancel_pending_silently(state, candles, now):
    for t in v9.trades(state):
        if t.get("pending") and not t.get("out"):
            t["out"], t["res"], t["pending"] = "Cancelled", 0.0, False


v12.limit_setup = _no_limit_setup            # v12.find_setup global naam se dhoondhta hai, to ye patch chalega
v12.pending_pass = _cancel_pending_silently  # v12.update_results bhi global naam se


def main():
    v14.main()


if __name__ == "__main__":
    main()

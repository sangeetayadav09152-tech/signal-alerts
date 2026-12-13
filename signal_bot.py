"""Launcher: workflow `python signal_bot.py` chalata hai.

Ab ye v10 (v9 strict SMC + diagnosis + WATCH alerts + paper-trade seekhna) chalata hai.
Agar v10 load hone mein kuch bhi fail ho to seedha v9 chalega, taaki bot band na ho.
"""
import signal_bot_v9

if __name__ == "__main__":
    try:
        import signal_bot_v10 as bot
    except Exception as e:
        print("v10 load error, v9 chal raha hai:", type(e).__name__, e)
        bot = signal_bot_v9
    bot.main()

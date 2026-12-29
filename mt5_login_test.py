"""XM MT5 demo login test. Sirf login check karta hai, koi order nahi lagata."""
import os
import sys
import time

import MetaTrader5 as mt5

TERMINAL = r"C:\Program Files\MetaTrader 5\terminal64.exe"


def main():
    try:
        login = int(os.environ["MT5_LOGIN"].strip())
        password = os.environ["MT5_PASSWORD"]
        server = os.environ["MT5_SERVER"].strip()
    except (KeyError, ValueError):
        print("FAIL: MT5 secrets missing ya login number galat hai")
        return 1

    for attempt in range(1, 4):
        if mt5.initialize(TERMINAL, login=login, password=password,
                          server=server, timeout=120000):
            info = mt5.account_info()
            if info is not None:
                demo = info.trade_mode == mt5.ACCOUNT_TRADE_MODE_DEMO
                print("LOGIN OK | demo:", demo, "| trade allowed:", info.trade_allowed)
                mt5.shutdown()
                return 0 if demo else 1
        print("Try", attempt, "fail:", mt5.last_error())
        mt5.shutdown()
        time.sleep(30)

    print("FAIL: login nahi hua")
    return 1


if __name__ == "__main__":
    sys.exit(main())

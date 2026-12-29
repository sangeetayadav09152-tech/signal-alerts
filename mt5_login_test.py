"""XM MT5 demo login test. Sirf login check, koi order nahi."""
import glob
import os
import subprocess
import sys
import time
import urllib.request

import MetaTrader5 as mt5

XM_URL = "https://download.mql5.com/cdn/web/xm.global.limited/mt5/xmglobal5setup.exe"


def find_xm():
    hits = glob.glob(r"C:\Program Files\*XM*\terminal64.exe")
    return hits[0] if hits else None


def install_xm():
    if find_xm():
        return find_xm()
    try:
        link = XM_URL
        if os.path.exists("xm_url.txt"):
            with open("xm_url.txt") as f:
                link = f.read().strip() or XM_URL
        request = urllib.request.Request(link, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        with urllib.request.urlopen(request, timeout=120) as reply, open("xmsetup.exe", "wb") as out:
            out.write(reply.read())
        subprocess.Popen(["xmsetup.exe" if os.name != "nt" else r".\xmsetup.exe", "/auto"])
    except Exception as e:
        print("XM installer nahi mila:", e)
        return None
    for _ in range(36):
        time.sleep(5)
        if find_xm():
            time.sleep(30)
            return find_xm()
    print("XM MT5 install nahi hua")
    return None


def show_logs():
    base = os.path.join(os.environ.get("APPDATA", ""), "MetaQuotes", "Terminal")
    for path in glob.glob(os.path.join(base, "*", "logs", "*.log")):
        with open(path, encoding="utf-16", errors="ignore") as f:
            print("--- MT5 log ---")
            print("".join(f.readlines()[-20:]))


def main():
    try:
        login = int(os.environ["MT5_LOGIN"].strip())
        password = os.environ["MT5_PASSWORD"]
        server = os.environ["MT5_SERVER"].strip()
    except (KeyError, ValueError):
        print("FAIL: MT5 secrets missing ya login number galat hai")
        return 1

    terminal = install_xm()
    if not terminal:
        print("FAIL: XM MT5 nahi mila, XM ka sahi download link chahiye")
        return 1
    print("Terminal:", terminal)
    subprocess.run(["taskkill", "/F", "/IM", "terminal64.exe"], check=False)

    config = os.path.abspath("start.ini")
    with open(config, "w", encoding="utf-16") as f:
        f.write(f"[Common]\nLogin={login}\nPassword={password}\nServer={server}\nNewsEnable=0\n")
    subprocess.Popen([terminal, "/config:" + config])
    time.sleep(60)

    result = 1
    for attempt in range(1, 4):
        if mt5.initialize(terminal, login=login, password=password,
                          server=server, timeout=60000):
            info = mt5.account_info()
            if info is not None:
                demo = info.trade_mode == mt5.ACCOUNT_TRADE_MODE_DEMO
                print("LOGIN OK | demo:", demo, "| trade allowed:", info.trade_allowed)
                result = 0 if demo else 1
                mt5.shutdown()
                break
        print("Try", attempt, "fail:", mt5.last_error())
        mt5.shutdown()
        time.sleep(20)
    else:
        print("FAIL: login nahi hua")
        show_logs()

    if os.path.exists(config):
        os.remove(config)
    return result


if __name__ == "__main__":
    sys.exit(main())

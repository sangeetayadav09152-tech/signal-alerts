"""Signal alerts bot.

Every hour GitHub Actions runs this script. It checks 1-hour candles with
EMA 9/21 + RSI + ATR (same rules as the Signal Desk app) and sends a Telegram
message when the signal changes to BUY or SELL (or goes back to WAIT).
On the very first run it also sends a short "bot started" message with the
current signal of every market, so you can confirm Telegram works.
The result of the last Telegram call is saved in state.json (key _telegram).
The token is picked out of the secret with a pattern, so extra pasted text is ignored.

Idea only, not financial advice. Test on a demo account.
"""
import json
import os
import re

import requests

MARKETS = {
    "GOLD (futures)": "GC=F",
    "EURUSD": "EURUSD=X",
    "GBPUSD": "GBPUSD=X",
    "USDJPY": "USDJPY=X",
    "BTCUSD": "BTC-USD",
    "ETHUSD": "ETH-USD",
}
STATE_FILE = "state.json"
LAST_TELEGRAM = {"v": "not called"}


def fetch(ticker):
    url = "https://query1.finance.yahoo.com/v8/finance/chart/" + ticker
    r = requests.get(
        url,
        params={"interval": "1h", "range": "1mo"},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=30,
    )
    r.raise_for_status()
    q = r.json()["chart"]["result"][0]["indicators"]["quote"][0]
    rows = [
        (h, l, c)
        for h, l, c in zip(q["high"], q["low"], q["close"])
        if h is not None and l is not None and c is not None
    ]
    return rows[:-1]  # drop the candle that is still forming


def ema(vals, n):
    k = 2 / (n + 1)
    out = [vals[0]]
    for v in vals[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def rsi(c, n=14):
    g = l = 0.0
    for i in range(1, n + 1):
        d = c[i] - c[i - 1]
        if d >= 0:
            g += d
        else:
            l -= d
    g /= n
    l /= n
    for i in range(n + 1, len(c)):
        d = c[i] - c[i - 1]
        g = (g * (n - 1) + max(d, 0)) / n
        l = (l * (n - 1) + max(-d, 0)) / n
    return 100.0 if l == 0 else 100 - 100 / (1 + g / l)


def atr(rows, n=14):
    trs = []
    for i in range(1, len(rows)):
        h, l, _ = rows[i]
        pc = rows[i - 1][2]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return sum(trs[-n:]) / n


def analyze(rows):
    closes = [r[2] for r in rows]
    if len(closes) < 40:
        return None
    e9 = ema(closes, 9)
    e21 = ema(closes, 21)
    r = rsi(closes)
    a = atr(rows)
    last = closes[-1]
    score = 0
    score += 1 if e9[-1] > e21[-1] else -1
    score += 1 if last > e21[-1] else -1
    if r > 55:
        score += 1
    elif r < 45:
        score -= 1
    score += 1 if e21[-1] > e21[-6] else -1
    signal = "WAIT"
    if score >= 3 and r < 70:
        signal = "BUY"
    elif score <= -3 and r > 30:
        signal = "SELL"
    return {"signal": signal, "price": last, "atr": a, "rsi": r}


def fmt(price, v):
    d = 5 if price < 10 else 3 if price < 1000 else 2
    return f"{v:.{d}f}"


def build_msg(name, res):
    p = res["price"]
    sl_d = res["atr"] * 2.0
    tp_d = sl_d * 1.5
    buy = res["signal"] == "BUY"
    sl = p - sl_d if buy else p + sl_d
    tp = p + tp_d if buy else p - tp_d
    icon = "\U0001F7E2" if buy else "\U0001F534"
    return (
        f"{icon} {res['signal']} signal: {name}\n"
        f"Entry (Yahoo): {fmt(p, p)}\n"
        f"Stop loss: {fmt(p, sl)}\n"
        f"Target: {fmt(p, tp)}\n"
        f"(SL {fmt(p, sl_d)} door, Target {fmt(p, tp_d)} door, 1:1.5)\n"
        f"RSI: {res['rsi']:.0f}\n\n"
        "Agar XM ka price alag hai, toh XM ke current price se utni hi doori pe "
        "SL aur target lagao. Sirf ek idea hai, pehle demo mein lo."
    )


def send(text):
    raw_token = os.environ.get("TELEGRAM_TOKEN") or ""
    raw_chat = os.environ.get("TELEGRAM_CHAT_ID") or ""
    m = re.search(r"\d{6,}:[A-Za-z0-9_-]{30,}", raw_token)
    c = re.search(r"-?\d+", raw_chat)
    token = m.group(0) if m else ""
    chat = c.group(0) if c else ""
    info = f"raw_token_len={len(raw_token)} token_ok={bool(token)} chat_ok={bool(chat)}"
    print(text)
    if not token or not chat:
        LAST_TELEGRAM["v"] = "not sent: " + info
        print(LAST_TELEGRAM["v"])
        return
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data={"chat_id": chat, "text": text},
            timeout=30,
        )
        LAST_TELEGRAM["v"] = f"{r.status_code} {r.text[:60]} | {info}"
    except Exception as e:
        LAST_TELEGRAM["v"] = "request failed: " + type(e).__name__ + " | " + info
    print("Telegram:", LAST_TELEGRAM["v"])


def main():
    try:
        with open(STATE_FILE) as f:
            state = json.load(f)
    except Exception:
        state = {}
    first = not any(k in state for k in MARKETS)
    lines = []
    for name, ticker in MARKETS.items():
        try:
            res = analyze(fetch(ticker))
        except Exception as e:
            print(name, "error:", e)
            lines.append(f"{name}: data nahi mila")
            continue
        if not res:
            continue
        sig = res["signal"]
        lines.append(f"{name}: {sig}")
        prev = state.get(name)
        if sig in ("BUY", "SELL") and prev != sig:
            send(build_msg(name, res))
        elif sig == "WAIT" and prev in ("BUY", "SELL"):
            send(f"\u26AA {name}: signal khatam (WAIT). Demo trade chal raha ho toh chart dekho.")
        state[name] = sig
    if first and lines:
        send(
            "\u2705 Signal bot chalu ho gaya. Abhi ka haal:\n"
            + "\n".join(lines)
            + "\n\nBUY ya SELL ka mauka banega toh yahan message aayega."
        )
    if LAST_TELEGRAM["v"] != "not called":
        state["_telegram"] = LAST_TELEGRAM["v"]
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


if __name__ == "__main__":
    main()

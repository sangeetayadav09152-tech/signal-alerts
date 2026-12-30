"""Manager: Telegram pe command do, ye signal bot aur auto trading sambhalta hai.

Commands: status | report | auto band | auto chalu | help
Har signal-bot run ke aakhir mein chalta hai, isliye jawab agle run pe aata hai.
Trading ke niyam ye khud nahi badalta: sirf batata hai.
"""
import json
import os
import re
import time

import requests

STATE_FILE = "state.json"
HELP = ("Manager commands:\nstatus - abhi kya chal raha hai\nreport - result aur sudhaar ki salah\n"
        "auto band - naye XM order roko\nauto chalu - XM order wapas chalu")


def get_updates(token, offset):
    r = requests.get(f"https://api.telegram.org/bot{token}/getUpdates",
                     params={"offset": offset, "timeout": 0}, timeout=20)
    r.raise_for_status()
    return r.json().get("result", [])


def _name(t):
    return t["name"].split(" (")[0]


def status(state):
    trades = state.get("_v9_trades", [])
    open_ = [t for t in trades if not t.get("out")]
    lines = ["Auto trading: " + ("BAND" if state.get("_mgr_auto_off") else "CHALU"),
             f"Bot ke khule setup: {len(open_)}"]
    for t in open_:
        wait = " (entry ka wait)" if t.get("pending") else ""
        lines.append(f"{_name(t)} {t['sig']} {t['short']} entry {t['entry']:.5g}{wait}")
    lines.append("XM ke asli order app mein dekho, ye list bot ke record ki hai.")
    return "\n".join(lines)


def report(state):
    done = [t for t in state.get("_v9_trades", []) if t.get("out") in ("TP", "SL", "BE")]
    if not done:
        return "Abhi koi trade band nahi hua."
    win = sum(t["out"] == "TP" for t in done)
    loss = sum(t["out"] == "SL" for t in done)
    lines = [f"Band trade: {len(done)} | TP {win} | SL {loss} | total {sum(t['res'] for t in done):+.2f}R"]
    pairs = {}
    for t in done:
        pairs.setdefault(_name(t), []).append(t["res"])
    for nm, res in sorted(pairs.items(), key=lambda p: sum(p[1])):
        lines.append(f"{nm}: {len(res)} trade, {sum(res):+.2f}R")
    if len(done) < 10:
        lines.append("Salah: 10 se kam trade hain, abhi kuch badalna jaldbazi hogi.")
    else:
        bad = [nm for nm, res in pairs.items() if len(res) >= 5 and sum(res) < 0]
        lines.append("Salah: " + (", ".join(bad) + " nuksan mein hai, band karne pe socho." if bad
                                  else "koi pair saaf nuksan mein nahi, chalne do."))
    return "\n".join(lines)


def handle(text, state, now):
    cmd = " ".join(text.lower().replace("/", " ").replace("_", " ").split())
    if cmd == "status":
        return status(state)
    if cmd == "report":
        return report(state)
    if cmd == "auto band":
        state["_mgr_auto_off"] = True
        return "Auto trading BAND. Naye order nahi lagenge. XM pe jo order/trade pehle se hain woh waise hi rahenge."
    if cmd == "auto chalu":
        if state.pop("_mgr_auto_off", None):
            state["_mgr_on_ts"] = now
        return "Auto trading CHALU. Ab se aane wale signal pe order lagenge."
    return HELP


def main(send, path=STATE_FILE, fetch=get_updates):
    token = re.search(r"\d{6,}:[A-Za-z0-9_-]{30,}", os.environ.get("TELEGRAM_TOKEN") or "")
    chat = re.search(r"-?\d+", os.environ.get("TELEGRAM_CHAT_ID") or "")
    if not token or not chat:
        return
    with open(path, encoding="utf-8") as f:
        state = json.load(f)
    updates = fetch(token.group(0), state.get("_mgr_offset", 0))
    if not updates:
        return
    replies = []
    for u in updates:
        state["_mgr_offset"] = u["update_id"] + 1
        msg = u.get("message") or {}
        # sirf aapki chat ke command maane jate hain
        if str(msg.get("chat", {}).get("id")) == chat.group(0) and msg.get("text"):
            replies.append(handle(msg["text"], state, int(time.time())))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    for text in dict.fromkeys(replies):  # ek hi jawab do baar nahi
        send(text)

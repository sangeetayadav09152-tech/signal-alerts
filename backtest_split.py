"""Sirf backtest ke liye: poora bot vs sirf 4H+Daily, 3 alag time period mein. Live bot isse use nahi karta."""


def section(line, trades):
    if not trades:
        return ""
    lo, hi = min(t["t"] for t in trades), max(t["t"] for t in trades)
    step = (hi - lo) / 3 or 1
    out = ["", "", "=== 4H+DAILY aur GOLD/GBPJPY TEST (alag time period) ==="]
    groups = (("Sab TF", trades), ("Sirf 4H+Daily", [t for t in trades if t["pid"] in ("H4", "D1")]))
    pick = ("GOLD (futures)", "GBPJPY")
    gg = [t for t in trades if t.get("name") in pick]
    groups += (("Gold+GBPJPY sab TF", gg),
               ("Sirf Gold", [t for t in gg if t["name"] == pick[0]]),
               ("Sirf GBPJPY", [t for t in gg if t["name"] == pick[1]]),
               ("Gold+GBPJPY 4H+Daily", [t for t in gg if t["pid"] in ("H4", "D1")]))
    for name, items in groups:
        out.append("")
        out.append(f"{name} (poora): " + line(items, "live_r"))
        for n in range(3):
            part = [t for t in items if min(int((t["t"] - lo) / step), 2) == n]
            out.append(f"  Period {n + 1}: " + line(part, "live_r"))
    return "\n".join(out)

"""Sirf backtest ke liye: setup A (abhi wala), B (Gold+GBPJPY), C (range wale trade hata ke), 3 alag time period mein.
Live bot isse use nahi karta."""

RANGE = set()  # (market, TF, time) jin CISD trade mein daily trend saaf nahi tha


def install(bt):
    """Backtest shuru hone se pehle: range wale CISD signal yaad rakho."""
    orig = bt.simulate

    def simulate(r, H1, j0, t):
        if "range mein" in r.get("why_txt", ""):
            RANGE.add((r["name"], r["pid"], t))
        return orig(r, H1, j0, t)

    bt.simulate = simulate


def section(line, trades):
    if not trades:
        return ""
    lo, hi = min(t["t"] for t in trades), max(t["t"] for t in trades)
    step = (hi - lo) / 3 or 1
    groups = (
        ("A: abhi wala (sab trade)", trades),
        ("B: sirf Gold+GBPJPY", [t for t in trades if t.get("name") in ("GOLD (futures)", "GBPJPY")]),
        ("C: range wale trade hata ke", [t for t in trades if (t["name"], t["pid"], t["t"]) not in RANGE]),
        ("Sirf range wale (jo C hatata hai)", [t for t in trades if (t["name"], t["pid"], t["t"]) in RANGE]),
    )
    out = ["", "", "=== SETUP A / B / C TEST (alag time period) ==="]
    for name, items in groups:
        out.append("")
        out.append(f"{name} (poora): " + line(items, "live_r"))
        for n in range(3):
            part = [t for t in items if min(int((t["t"] - lo) / step), 2) == n]
            out.append(f"  Period {n + 1}: " + line(part, "live_r"))
    return "\n".join(out)

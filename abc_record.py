"""Setup A / B / C ka live test record. Sirf state.json mein likhta hai: na Telegram message, na order.

A = bot ke sab trade, B = unme se Gold + GBPJPY, C = unme se range wale (daily trend saaf nahi) hata ke.
B aur C ke liye trade pehle se _v9_trades mein hain; yahan sirf range wale CISD signal ka nishan rakhte hain.
_abc_from = test shuru hote waqt ka aakhri trade id (iske baad wale trade ginte hain).
"""


def install(v9):
    orig = v9.find_setup

    def find_setup(name, data, prof, state, now):
        r = orig(name, data, prof, state, now)
        try:
            state.setdefault("_abc_from", state.get("_v9_seq", 0))
            if r and "range mein" in r.get("why_txt", ""):
                key = [name, r["pid"], r.get("cisd")]
                seen = state.setdefault("_abc_range", [])
                if key not in seen:
                    seen.append(key)
        except Exception as e:
            print("abc record error:", type(e).__name__, e)
        return r

    v9.find_setup = find_setup

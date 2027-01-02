"""Scanner test 2 (sirf record): setup_scan jaisa, par trend filter sirf Daily. Result state.json ke "_scan2" mein."""
import json
import os
import tempfile

import setup_scan


def daily_trend(v9, h4, d1):
    return {"BUY": "BUYING", "SELL": "SELLING"}.get(v9.htf_bias(d1), "WAIT")


def main(v9, path="state.json", scan=None):
    with open(path) as f:
        state = json.load(f)
    fd, tmp = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w") as f:
        json.dump({"_scan": state.get("_scan2", {})}, f)
    old = setup_scan.trend
    setup_scan.trend = daily_trend
    try:
        setup_scan.main(v9, tmp, scan)
        with open(tmp) as f:
            state["_scan2"] = json.load(f)["_scan"]
    finally:
        setup_scan.trend = old
        os.remove(tmp)
    with open(path, "w") as f:
        json.dump(state, f, indent=2)

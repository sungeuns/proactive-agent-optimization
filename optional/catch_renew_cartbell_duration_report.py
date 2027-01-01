"""Third trial. Compare the same seller bytes under two native expiration requests."""

import sys

from . import catch_renew_cartbell as audit
from .catch_renew_cartbell import duration, need, old, score

OUT = duration.ROOT / "results/measured/catch-renew-cartbell-duration.json"


def run():
    rows = []
    unknown = samples = baskets = denied = 0
    for mode in ["first", "repeat"]:
        doc = audit.load(duration, mode)
        part, n = audit.inspect(doc, duration)
        rows.extend(part)
        unknown += n
        samples += len(doc["trial"]["stream"]["capture"]["frames"]) * 4
        baskets += len(doc["rows"])
        denied += sum(r["basket"]["cart"] is None for r in doc["rows"])
    return {
        "observed": rows,
        "totals": score.totals(rows),
        "methods": ["change2100", "planned2100", "change650", "planned650"],
        "baskets": baskets,
        "denied": denied,
        "unknown": unknown,
        "samples": samples,
        "holds": score.totals([r for r in rows if r["cause"] == "전량 선점"]),
        "announced": score.totals([r for r in rows if r["cause"] != "전량 선점"]),
        "thresholds": {
            str(t): [sum(r["lanes"][i]["valid"] >= t for r in rows) for i in range(4)]
            for t in [400, 480, 490, 500, 510, 520, 600, 800, 1000]
        },
    }


if __name__ == "__main__":
    report = run()
    raw = old.lab.canonical(report)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
    print({k: v for k, v in report.items() if k != "observed"})

"""Post hoc replay of real receipt times. No counterfactual card is invented."""

import json
from collections import Counter

from tools import offerwatch_renew_firstwake_guard as guard

from . import catch_renew_firstwake_price as study

OUT = study.OUT.with_name("catch-renew-firstwake-deadline.json")


def replay():
    data = study.frozen()
    summary = study.summarize(data)
    report = {"input": study.PIN, "original": summary["total"], "estimates": []}
    for skew in (-250, 0, 250):
        for reserve in (0, 50, 100, 200, 300, 500):
            counts = {
                p: {
                    k: Counter(kept=0, late=0, heldGood=0, heldLate=0)
                    for k in ("html", "ld")
                }
                for p in summary["total"]
            }
            for shop in data["stores"]:
                for m, log in shop["clients"].items():
                    name, kind = study.client.LANES[m]
                    count = counts[name][kind]
                    for e in log["events"]:
                        if "shown" not in e.get("screen", {}):
                            continue
                        shown = e["screen"]["shown"]
                        case = max(
                            (
                                c
                                for c in shop["cases"]
                                if c["open"]["saved"] <= e["received"]
                            ),
                            key=lambda c: c["target"],
                        )
                        study.need(case["goal"] == 95000)
                        watch = {
                            "store": "trial",
                            "sku": "INBOX-0",
                            "prior": e["before"],
                            "enabled": True,
                            "limit": 100000,
                        }
                        deadline = {
                            "store": "trial",
                            "sku": "INBOX-0",
                            "currency": "KRW",
                            "price": case["goal"],
                            "until_ms": case["restore"] + skew,
                        }
                        result = guard.review(
                            watch, e["reply"], deadline, e["received"], reserve
                        )
                        late = shown >= case["close"]["begin"]
                        if result["action"] == "hold":
                            count["heldLate" if late else "heldGood"] += 1
                        else:
                            count["late" if late else "kept"] += 1
            for p, variants in counts.items():
                for k, r in variants.items():
                    orig = summary["total"][p][k]
                    study.need(
                        r["heldLate"] + r["late"] == orig["late"]
                        and r["kept"] + r["heldGood"] == orig["shown"]
                    )
            report["estimates"].append(
                {"skewMs": skew, "reserveMs": reserve, "total": counts}
            )
    return report


def check():
    r = replay()
    study.need(r == json.loads(OUT.read_bytes()))
    return r


if __name__ == "__main__":
    print(json.dumps(check()["estimates"][8]))

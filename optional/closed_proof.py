"""Read back merchant changes, private operations and isolated screen observations."""

import json
from pathlib import Path

from examples.companion.notice import MODES, choose, emit

from .closed_evidence import END, check, files, score

ROOT = Path(__file__).resolve().parents[1]
CASES = ("late", "early", "wording", "lost")


def campaign(row):
    label = row["case"]
    seed = row["initial"]
    check(set(row["profiles"]) == set(MODES) and len(row["windows"]) == 2)
    check(
        seed["rev"] == 0
        and not seed["shipping"]
        and not seed["item"]
        and seed["price"] == 100000
        and seed["stock"] is True
        and seed["price_html"]
        and seed["terms"] == {"minimum": 100000, "fee": 15000, "before_coupon": False}
    )
    check(row["delta"] > END + 1000)
    spent = set()
    events = []
    for i, w in enumerate(row["windows"]):
        ready = i == int(label != "early")
        state = w["source"]
        check(
            state
            == seed
            | {
                "rev": 1 + i,
                "shipping": True,
                "terms": {
                    "minimum": 100000 if label == "early" else 99000,
                    "fee": 15000,
                    "before_coupon": ready,
                },
            }
        )
        check(
            w["same"] == 1 + i
            and w["due"] == (90000 if ready else 105000)
            and w["edit"] < 0
        )
        receiving = set(MODES) - {"product"} if not (i and label == "lost") else set()
        check(set(w["sent"]) == set(w["reports"]) == receiving)
        check(all(0 <= t < END for t in w["sent"].values()))
        check(
            set(w["frames"]) == set(MODES)
            and all(e["mode"] in receiving for e in w["requests"])
        )
        check((set(w["after"]) == set(MODES)) if i else w["after"] is None)
        out = {}
        for m, profile in row["profiles"].items():
            check(profile["arm"] <= profile["closed"] <= row["windows"][0]["edit"])
            f = w["frames"][m]
            v = score(f)
            report = w["reports"].get(m)
            req = [e for e in w["requests"] if e["mode"] == m]
            action = "none"
            if m in receiving:
                body = emit(m, state, label == "wording")
                check(report["bytes"] == len(body.encode()))
                action = "closed" if m in spent else choose(m, 1 + i, body)
                check(report["action"] == action)
            quote = action == "quote"
            if quote:
                spent.add(m)
                check([e["op"] for e in req] == ["public", "private"])
                public, q = req
                trace = report["trace"]
                check(q["due"] == w["due"] and q["http"] > 0 and q["callbacks"] == 5)
                check(
                    w["sent"][m]
                    <= trace["ready"]
                    <= trace["read"]
                    <= public["start"]
                    <= public["end"]
                    <= trace["ask"]
                    <= q["start"]
                    <= q["end"]
                    <= trace["reply"]
                    < END
                )
                if "accepted" in trace:
                    check(
                        ready
                        and trace["status"] == "sent"
                        and trace["reply"] <= trace["send"] <= trace["accepted"] < END
                    )
                if v["spans"]:
                    check("accepted" in trace and v["spans"][0][0] >= trace["send"])
            else:
                check(
                    not req and not v["spans"] and (not report or "trace" not in report)
                )
            if i:
                after = w["after"][m]
                check(END < after["opened"] <= after["inspect"] < f[-1][0] - 850)
                old = events[0]["out"][m]["final"]
                check(after["status"] == (trace["status"] if quote else old))
            else:
                check(f[-1][0] <= row["delta"] + row["windows"][1]["edit"])
            out[m] = v | {
                "action": action,
                "final": trace["status"]
                if quote
                else (events[0]["out"][m]["final"] if i else "armed"),
                "accepted": trace.get("accepted") if quote else None,
                "quote": q["start"] if quote else None,
                "size": report["bytes"] if report else 0,
            }
        events.append(
            {
                "out": out,
                "due": w["due"],
                "rev": state["rev"],
                "delivery": state["terms"],
            }
        )
    return {"case": label, "events": events}


def signals(d, reverse):
    check(d["orders"] == 0 and d["reverse"] is reverse)
    check(tuple(r["case"] for r in d["rows"]) == (CASES[::-1] if reverse else CASES))
    rows = [campaign(r) for r in d["rows"]]
    if reverse:
        rows.reverse()
    totals = {}
    for m in MODES:
        panels = [w["out"][m] for row in rows for w in row["events"]]
        correct = 0
        for row in rows:
            count = sum(len(w["out"][m]["spans"]) for w in row["events"])
            correct += int(
                count == 1
                and all(not w["out"][m]["flags"] for w in row["events"])
                and any(w["out"][m]["hit"] and w["due"] == 90000 for w in row["events"])
            )
        totals[m] = {
            "hits": correct,
            "checks": sum(v["quote"] is not None for v in panels),
            "frames": sum(v["frames"] for v in panels),
            "gap": max(v["gap"] for v in panels),
            "bytes": sum(v["size"] for v in panels),
            "problems": sum(bool(v["flags"]) for v in panels),
        }
    check(sum(r["checks"] for r in totals.values()) == d["quotes"])
    return {"cases": rows, "summary": totals}


def collect(read=lambda p: (ROOT / p).read_bytes()):
    return {
        "clock": files(read),
        "signal": [
            signals(json.loads(read("results/closed-signal" + s + ".json")), bool(s))
            for s in ("", "-repeat")
        ],
    }


if __name__ == "__main__":
    for k, runs in collect().items():
        for run in runs:
            print(k, run["summary"])

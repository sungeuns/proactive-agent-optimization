"""Score only exact, single, in-time displays in the dropped-signal follow-up."""

import json

from examples.companion.notice import choose, emit

from .closed_evidence import END, ROOT, check, score

TIMES = {"event": [], "once": [5750], "twice": [1650, 5750]}
LABELS = ("normal", "lost", "first", "both", "delayed")


def assess(r):
    label = r["case"]
    first = label == "first"
    eligible = 0 if first else 1
    windows = r["windows"]
    check(label in LABELS and len(windows) == 2 and set(r["rows"]) == set(TIMES))
    check(0 < windows[0]["start"] < windows[1]["start"] - END)
    for i, w in enumerate(windows):
        state = w["state"]
        check(
            state["price"] == 100000
            and state["stock"] is True
            and state["shipping"] is True
            and state["item"] is False
            and state["rev"] == i + 1
        )
        check(
            state["terms"]
            == {
                "minimum": 100000 if first else 99000,
                "before_coupon": i == eligible,
                "fee": 15000,
            }
        )
        check(w["due"] == (90000 if i == eligible else 105000))
        check(
            w["sent"]
            == (
                label != "both" and (i == 1 if first else (i == 0 or label == "normal"))
            )
        )
        check(
            all(
                e["mode"] in TIMES and 0 <= e["start"] <= e["end"] < END
                for e in w["requests"]
            )
        )
    results = {}
    for m, d in r["rows"].items():
        check(
            d["arm"] <= d["closed"] <= 0
            and windows[-1]["start"] + END
            < d["open"]
            <= d["inspect"]
            < d["frames"][-1][0] - 900
        )
        epoch = windows[eligible]["start"]
        v = score([[t - epoch, *rest] for t, *rest in d["frames"]])
        check(d["frames"][0][0] < windows[0]["start"])
        assigned = TIMES[m]
        polls = d["checks"]
        check([q["scheduled"] for q in polls] == assigned[: len(polls)])
        for q in polls:
            check(q["scheduled"] <= q["start"] <= q["end"] and q["bytes"] > 0)
            if q["rev"] is not None:
                w = windows[q["rev"] - 1]
                check(q["end"] >= w["start"] and q["start"] < w["start"] + END)
            else:
                check(
                    all(
                        q["start"] < w["start"] or q["end"] >= w["start"] + END
                        for w in windows
                    )
                )
        incoming = d["arrivals"]
        check(
            [e["rev"] for e in incoming if e["source"] == "event"]
            == [i + 1 for i, w in enumerate(windows) if w["sent"]]
        )
        check(
            [e["rev"] for e in incoming if e["source"] == "timer"]
            == [q["rev"] for q in polls if q["rev"]]
        )
        spent = None
        for e in incoming:
            w = windows[e["rev"] - 1]
            check(
                e["source"] in ("event", "timer")
                and w["start"] <= e["stamp"] < w["start"] + END
            )
            decision = (
                "closed"
                if spent
                else choose("json", e["rev"], emit("json", w["state"], False))
            )
            check(e["action"] == decision)
            if decision == "quote":
                spent = e
                trace = e["trace"]
                check(
                    e["rev"] == eligible + 1
                    and e["stamp"] - epoch
                    <= trace["ready"]
                    <= trace["read"]
                    <= trace["ask"]
                    <= trace["reply"]
                    < END
                )
        req = [
            (i, a)
            for i, w in enumerate(windows)
            for a in w["requests"]
            if a["mode"] == m
        ]
        if spent:
            check(
                [(i, a["op"]) for i, a in req]
                == [(eligible, "public"), (eligible, "private")]
            )
            q = req[1][1]
            check(
                q["due"] == 90000
                and q["callbacks"] == 5
                and trace["ask"] <= q["start"] <= q["end"] <= trace["reply"]
            )
            check(d["status"] == trace["status"])
            check(all(p["start"] <= epoch + trace["ask"] for p in polls))
        else:
            check(d["status"] == "armed" and not req and len(polls) == len(assigned))
        if v["spans"]:
            check(
                spent
                and d["status"] == "sent"
                and trace["send"] <= v["spans"][0][0]
                and trace["accepted"] < END
            )
        results[m] = v | {
            "polls": len(polls),
            "messages": sum(w["sent"] for w in windows),
            "extra_bytes": sum(q["bytes"] for q in polls),
            "quotes": int(bool(spent)),
            "source": spent["source"] if spent else None,
        }
    return results


def analyse(d, reverse):
    check(tuple(r["case"] for r in d["rows"]) == (LABELS[::-1] if reverse else LABELS))
    check(d["orders"] == 0 and d["reverse"] is reverse)
    rows = {r["case"]: assess(r) for r in d["rows"]}
    summary = {}
    for m in TIMES:
        cells = [r[m] for r in rows.values()]
        summary[m] = {
            k: sum(r[k] for r in cells)
            for k in ("hit", "polls", "messages", "extra_bytes", "quotes", "frames")
        }
        summary[m]["gap"] = max(r["gap"] for r in cells)
        summary[m]["issues"] = sum(bool(r["flags"]) for r in cells)
    check(sum(r["quotes"] for r in summary.values()) == d["quotes"])
    return {"rows": rows, "summary": summary}


def collect(read=lambda f: (ROOT / f).read_bytes()):
    return [
        analyse(json.loads(read("results/closed-recovery" + s + ".json")), bool(s))
        for s in ("", "-repeat")
    ]


if __name__ == "__main__":
    for record in collect():
        print(record["summary"])

"""Verify isolated local sale-to-screen runs and export paired measurements."""

import json
import re
import sys
from collections import Counter, defaultdict
from statistics import median

from tools import offerwatch_renew_readycast_audit as timing

from . import catch_renew_readycast as study
from . import catch_renew_readycast_visual_capture as capture
from .catch_renew_readycast import exact, need, old, stamps

PINS = {
    "first": "dfa21ebf0a57e5def168bd3e92c71b027b6adda365c0711eb5c19575c8e0213c",
    "repeat": "b6c3184054ac82b3880ec0fe82c1a14b7751d421962807ca2068550f342ee7fc",
}
OUT = capture.ROOT / "results/measured/catch-renew-readycast-visual.json"
EXPORT = capture.ROOT / "examples/renew-readycast/lab.csv"
ARMS = {
    ("start", False): "START",
    ("start", True): "STORE",
    ("both", False): "AGENT",
    ("both", True): "ALL",
}
BUDGETS = (650, 800, 1100, 1500)


def load(mode):
    raw = capture.path(mode).read_bytes()
    exact(old.lab.digest(raw), PINS[mode])
    doc = json.loads(raw, object_pairs_hook=old.lab.unique)
    need(old.lab.canonical(doc) == raw)
    exact(doc["sources"], capture.sources())
    return doc["trace"]


def pixels(sale, row):
    t = row["begin"]
    exact(sale["start"], t)
    exact(sorted(sale), ["events", "frames", "start"])
    expect = {str(r["id"]): r["callback"][0] for r in row["results"] if r["emitted"]}
    exact(sorted(sale["events"]), sorted(expect))
    for key, (call, before, after, ref) in sale["events"].items():
        exact(call, expect[key])
        stamps(t, call, before, after, row["end"])
        need(type(ref) is int and ref >= 1)
    ranges = [[] for _ in range(4)]
    last = t
    partial = Counter()
    for line in sale["frames"]:
        for i, (before, after, label) in zip(range(4), line, strict=True):
            stamps(last, before, after, row["end"])
            last = after
            need(label in ("blank", "exact", "wrong", "unknown"))
            if label == "unknown":
                partial[i] += 1
            intervals = ranges[i]
            if label in ("exact", "wrong"):
                key = str(i + 1)
                need(key in expect and expect[key] <= after)
                if before < expect[key]:
                    partial[i] += 1
                    continue
                if (
                    intervals
                    and intervals[-1][3]
                    and intervals[-1][2] == label
                    and after - intervals[-1][1] <= 100000
                ):
                    intervals[-1][1] = before
                else:
                    intervals.append([after, before, label, True])
            elif intervals:
                intervals[-1][3] = False
    need(last - t >= 1570000)
    for i, (r, intervals) in enumerate(zip(row["results"], ranges, strict=True)):
        entry = {
            "sourceUs": row["received"] - t,
            "callbackUs": r["callback"][0] - t,
            "checkedUs": r["events"][-1][2] - t,
            "unknown": partial[i],
            "sent": int(r["emitted"]),
            "segments": len(intervals),
            "seenUs": None,
            "durationUs": None,
            "accurate": None,
        }
        if intervals:
            first, final, label, _ = intervals[0]
            need(final > first)
            entry.update(
                seenUs=first - t,
                durationUs=final - first,
                accurate=int(label == "exact"),
            )
        yield entry


def inspect(doc, mode):
    exact(
        {k: v for k, v in doc.items() if k not in ("until", "runs", "templates")},
        {**old.host.EXPECTED, "sessions": 4, "mode": mode},
    )
    need(len(doc["templates"]) == 4)
    for images in doc["templates"]:
        exact(sorted(images.values()), ["blank", "exact", "wrong"])
        need(all(re.fullmatch("[a-f0-9]{64}", k) for k in images))
    cases = list(ARMS)
    if mode == "repeat":
        cases.reverse()
    end = 0
    for (agent, hot), run in zip(cases, doc["runs"], strict=True):
        metrics = run["metrics"]
        screens = run["screens"]
        exact(screens["hot"], hot)
        kb = screens["sellerKiB"]
        need(type(kb) is int and (kb > 0 if hot else kb == 0))
        end, summary = study.run(metrics, agent, 1500, doc["until"], end)
        samples = []
        for i, (s, row) in enumerate(
            zip(screens["frames"], metrics["rows"][1::2], strict=True), 1
        ):
            for j, item in enumerate(pixels(s, row), 1):
                samples.append({"id": f"{mode}_{i}_{j}", **item})
        yield (
            ARMS[agent, hot],
            {"prepUs": summary["startUs"], "pssKiB": kb + summary["pssKiB"]},
            samples,
        )


def ceil_ms(v):
    return (v + 999) // 1000


def export(groups, deadline):
    lines = [timing.HEADER]
    for name, values in groups.items():
        for x in values:

            def ms(k, x=x):
                return ceil_ms(x[k]) if x[k] is not None else ""

            seen = ms("seenUs")
            duration = (
                0 if seen == "" else (x["seenUs"] + x["durationUs"]) // 1000 - seen
            )
            row = [
                x["id"],
                name,
                1,
                deadline,
                "",
                ms("sourceUs"),
                ms("checkedUs"),
                ms("callbackUs"),
                seen,
                duration if seen != "" else "",
                x["accurate"] if seen != "" else "",
                x["segments"],
            ]
            lines.append(",".join(map(str, row)))
    return ("\n".join(lines) + "\n").encode()


def summary(samples):
    def describe(seq):
        seq = sorted(v for v in seq if v is not None)
        if not seq:
            return None
        return {"median": median(seq), "p95": seq[(95 * len(seq) - 1) // 100]}

    seen = [s for s in samples if s["segments"]]
    return {
        "units": len(samples),
        "sent": sum(v["sent"] for v in samples),
        "visible": len(seen),
        "unknownFrames": sum(v["unknown"] for v in samples),
        "extraSegments": sum(v["segments"] - 1 for v in seen),
        "firstWrong": sum(1 - v["accurate"] for v in seen),
        "screenAfterCallbackUs": describe(v["seenUs"] - v["callbackUs"] for v in seen),
        "timing": {
            k: describe(v[k] for v in samples)
            for k in ["sourceUs", "callbackUs", "seenUs", "durationUs"]
        },
        "timely": {
            str(t): sum(
                int(
                    v["accurate"]
                    and v["durationUs"] >= 500000
                    and v["seenUs"] + 500000 <= 1000 * t
                )
                for v in seen
            )
            for t in BUDGETS
        },
    }


def compute():
    rows = defaultdict(list)
    prep = defaultdict(list)
    for mode in PINS:
        for name, base, samples in inspect(load(mode), mode):
            rows[name].extend(samples)
            prep[name].append(base)
    groups = {k: summary(v) for k, v in rows.items()}
    for d in BUDGETS:
        audit = timing.summarize(export(rows, d))
        exact(audit["comparable"], 24)
        for name, m in audit["methods"].items():
            exact(m["hits"], groups[name]["timely"][str(d)])
    return {"inputs": PINS, "groups": groups, "resources": prep}, export(rows, 800)


if __name__ == "__main__":
    report, data = compute()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("x") as f:
            json.dump(report, f, sort_keys=True, indent=2)
            f.write("\n")
        with EXPORT.open("xb") as f:
            f.write(data)
    exact(json.loads(OUT.read_bytes()), report)
    need(EXPORT.read_bytes() == data)
    for k, v in report["groups"].items():
        print(
            k,
            v["timely"],
            v["timing"]["seenUs"],
            v["unknownFrames"],
            v["extraSegments"],
        )

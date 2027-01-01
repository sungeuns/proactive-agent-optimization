"""Separate threshold sensitivity, observation uncertainty and artificial queue cost."""

from . import catch_renew_stockbell as study
from .catch_renew_cartbell_bounds import compare
from .catch_renew_readycast import exact, need, old

OUT = study.OUT.with_name("catch-renew-stockbell-bounds.json")


def intervals(mode):
    doc = study.load(mode)
    lab = doc["trial"]["stream"]
    views = list(zip(*lab["capture"]["frames"], strict=True))
    rows = doc["rows"]
    for i, r in enumerate(rows):
        if r["step"][0] != "silentHold":
            continue
        interrupted = r["pulse"]["at"]
        first = rows[i - 1]["pulse"]["at"]
        end = rows[i + 1]["store"]["before"]
        edges = []
        for v in views:
            part = [(a, b, c) for a, b, c in v if a >= first and b < end]
            exacts = [j for j, (_, _, c) in enumerate(part) if c == "exact"]
            need(exacts)
            head, tail = exacts[0], exacts[-1]
            need(part[head][1] < r["store"]["before"])
            need(all(x[2] == "exact" for x in part[head : tail + 1]))
            need(
                all(
                    part[k][1] - part[k - 1][0] <= 100000
                    for k in range(head + 1, tail + 1)
                )
            )
            # No uncertain read between the last visible frame and the first empty one.
            need(tail + 1 < len(part) and part[tail + 1][2] == "blank")
            need(
                part[tail + 1][0] >= interrupted
                and part[tail + 1][1] - part[tail][0] <= 100000
            )
            lo = max(0, part[tail][0] - interrupted)
            hi = part[tail + 1][1] - r["store"]["before"]
            edges.append((lo, hi, False, False))
        yield edges


def audit():
    report = study.report()
    edges = [v for m in ("fast", "back") for v in intervals(m)]
    rows = [r for r in report["speed"]["observed"] if r["interruption"] == "silentHold"]
    for point, row in zip(edges, rows, strict=True):
        for (lo, hi, _, _), lane in zip(point, row["lanes"], strict=True):
            exact([lo, hi], [lane["lastUs"], lane["outerUs"]])
    groups = {}
    for key, picks in {
        "all": list(range(len(rows))),
        "received": [i for i, r in enumerate(rows) if not r["lost"]],
        "lost": [i for i, r in enumerate(rows) if r["lost"]],
        "local": [i for i, r in enumerate(rows) if not (r["lag"] or r["lost"])],
    }.items():
        arms = list(zip(*(edges[i] for i in picks), strict=True))
        groups[key] = [compare(arms[i], arms[i + 1]) for i in (0, 2)]
    thresholds = {}
    for name, d in report.items():
        eligible = [r for r in d["observed"] if r["kind"] != "unknown"]
        thresholds[name] = {
            str(t): [
                sum(r["lanes"][i]["valid"] >= t for r in eligible) for i in range(4)
            ]
            for t in (100, 500, 800, 1000)
        }
        exact(thresholds[name]["500"], [s["timely"] for s in d["totals"]])
    return {"intervals": groups, "thresholds": thresholds}


if __name__ == "__main__":
    import sys

    result = audit()
    raw = old.lab.canonical(result)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(raw == OUT.read_bytes())
    print(result)

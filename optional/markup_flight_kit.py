"""Validate cart groups and replay hypothetical arrival windows without the store."""

import argparse
import json
import re
from hashlib import sha256

from . import markup_flight as lab
from .markup_live import END, RUNS, exact, fields, need, parse

ROOT = lab.live.ROOT
KIT = ROOT / "docs/markup-flight-data.js"
SIZES = [4, 12, 24]
RUSH = lab.PLAN.with_name("markup-flight-rush-plan.ko.md")
WINDOW = lab.PLAN.with_name("markup-flight-window-plan.ko.md")


def measured(run):
    return lab.measured(run).with_name(f"markup-flight-rush-{run}.json")


def digest(plan):
    return sha256(plan.read_bytes()).hexdigest()


def check_rush(run, data):
    fields(
        data,
        (
            "run",
            "browser",
            "end",
            "plan_sha256",
            "enrollments",
            "orders",
            "quoteCount",
            "cartCount",
            "rows",
        ),
    )
    need(run in RUNS)
    exact(data["run"], run)
    exact(data["plan_sha256"], digest(RUSH))
    exact(data["end"], END)
    exact(data["orders"], 0)
    need(
        isinstance(data["browser"], str)
        and re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", data["browser"])
    )
    sequence = SIZES[::-1] if run == "first" else SIZES
    ids = list(range(lab.N))
    if run == "repeat":
        ids.reverse()
    keys = set(lab.ROW).difference(("send", "receipt", "insert", "ack", "screens")) | {
        "size",
        "trial",
        "groups",
        "batches",
    }
    scores = []
    for i, (r, size) in enumerate(
        zip(data["rows"], sequence + sequence[::-1], strict=True)
    ):
        fields(r, keys)
        exact(
            [r["name"], r["method"], r["trial"], r["size"]], ["rush", "batch", i, size]
        )
        lab.public(r, "rush", "batch")
        exact(r["withdrawn"], [])
        exact(r["checks"], ids)
        exact(r["carts"], [r["probe"]] * lab.N)
        marks = r["batches"]
        need(
            isinstance(marks, list)
            and len(marks) == 6
            and all(type(t) is int for t in marks)
        )
        need(type(r["done"]) is int and r["done"] >= marks[-1])
        floor = r["cartAt"]
        hits = []
        timely = []
        for g, start in zip(r["groups"], range(0, lab.N, size), strict=True):
            fields(g, ("checks", "done", "send", "receipt", "insert", "ack", "screens"))
            chunk = ids[start : start + size]
            exact(g["checks"], chunk)
            for finish in marks[start // 4 : (start + size) // 4]:
                need(finish > floor)
                floor = finish
            need(type(g["done"]) is int and g["done"] >= floor)
            score = lab.displays(g | {"probe": r["probe"]}, "rush", chunk)
            floor = max(
                t
                for t in (g["done"], g["receipt"], g["insert"], g["ack"])
                if t is not None
            )
            if score["hits"]:
                hits.extend(chunk)
                timely.append(g["ack"])
        need(floor <= r["done"])
        scores.append(
            {
                "size": size,
                "trial": i,
                "run": run,
                "hits": len(hits),
                "first": min(timely, default=None),
                "last_cart": marks[-1],
                "shown": hits,
            }
        )
    exact(
        [data[k] for k in ("enrollments", "quoteCount", "cartCount")],
        [6 * 24, 6 * 2, 6 * 25],
    )
    return scores


def rush_report():
    trials = []
    for run in RUNS:
        trials.extend(check_rush(run, parse(measured(run).read_bytes())))
    groups = []
    for size in SIZES:
        rows = [t for t in trials if t["size"] == size]
        groups.append(
            {
                "size": size,
                "hits": sum(r["hits"] for r in rows),
                "eligible": 24 * len(rows),
                "first": min(
                    (r["first"] for r in rows if r["first"] is not None), default=None
                ),
            }
        )
    return {"plan_sha256": digest(RUSH), "trials": trials, "groups": groups}


def window(arrivals, scale, ms):
    # Groups close at a half-open boundary anchored to the first waiting request.
    pending = sorted((a - min(arrivals)) * scale for a in arrivals)
    reads, queued = 1, 0
    while pending:
        reads += 1
        finish = pending[0] + ms * 1000
        index = 1
        while index < len(pending) and pending[index] < finish:
            index += 1
        queued += sum(finish - a for a in pending[:index])
        pending = pending[index:]
    return reads, queued


def windows(records):
    arrivals = [
        row["arrivals"]
        for data in records.values()
        for row in data["rows"]
        if row["name"] in lab.PRIMARY
    ]
    result = []
    for scale in (1, 10, 100):
        for ms in (0, 1, 2, 5, 10, 20, 50, 100):
            costs = [window(a, scale, ms) for a in arrivals]
            total = sum(n for n, _ in costs)
            result.append(
                {
                    "scale": scale,
                    "wait_ms": ms,
                    "trials": len(costs),
                    "reads": total,
                    "with_carts": total + len(costs) * 3,
                    "tenfold": sum(10 * n <= 25 for n, _ in costs),
                    "queued_us": sum(q for _, q in costs),
                }
            )
    return {"plan_sha256": digest(WINDOW), "rows": result}


def project(row, score):
    return {
        "old": sum(row["old"][k] for k in ("unit", "shipping")),
        "actual": row["probe"]["total"],
        "seen": sum(row["offers"][0][k] for k in ("unit", "shipping")),
        "reads": score["queries"],
        "carts": score["checks"],
        "eligible": score["eligible"],
        "hits": score["hits"],
        "ready": max(row["received"]),
        "ack": row["ack"],
        "done": row["done"],
        "receipt": row["receipt"],
        "overlap": row["release"] >= 0,
        "changed": row["changed"],
        "arrivals": len(row["arrivals"]),
    }


def render(records, rush):
    result = {
        "runs": {},
        "end": END,
        "primary": list(lab.PRIMARY),
        "rush": rush["groups"],
    }
    for run, record in records.items():
        scores = lab.audit(run, record)
        out = result["runs"][run] = {}
        for row in record["rows"]:
            name, m = row["name"], row["method"]
            out.setdefault(name, {})[m] = project(row, scores[name, m])
            if (run, name, m) == ("first", "postage", "batch"):
                result["example"] = sorted(
                    a - min(row["arrivals"]) for a in row["arrivals"]
                )
    return "window.OfferFlight = " + json.dumps(result, separators=(",", ":")) + ";\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    records = {run: parse(lab.measured(run).read_bytes()) for run in RUNS}
    rush = rush_report()
    bundle = render(records, rush)
    for name, result in (("window", windows(records)), ("rush", rush)):
        p = lab.OUT.with_name("markup-flight-" + name + ".json")
        if args.write:
            p.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        exact(parse(p.read_bytes()), result)
    if args.write:
        KIT.write_bytes(bundle.encode())
    need(KIT.read_bytes() == bundle.encode())
    print("Validated display groups and 32 arrival traces", rush["groups"])


if __name__ == "__main__":
    main()

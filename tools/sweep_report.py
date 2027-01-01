"""Recompute time, transport and display counts for the standalone watch planner."""

import argparse
import json

from optional import h2_prices
from optional.woo.screen import inspect
from optional.woo.sweep_trial import CASES, KEYS, REPORT, RETRIES, RETRY_REPORT

from .slot_report import ROOT, render

TEMPLATE = ROOT / "tools/sweep-report.tpl"
OUTPUT = ROOT / "docs/sweep-report.ko.html"


def project(t):
    kind, shift = t["spec"]
    rounds = t["rounds"]
    base = t["base"]
    start = rounds[2]["change"][1] - base
    end = rounds[4]["change"][0] - base
    eligible = kind not in ("fee", "revoke")
    if (
        len(rounds) != 5
        or t["offset"] != 95 - shift * 10
        or start >= end
        or (t["withdrawn"] is None) != (kind != "revoke")
    ):
        raise ValueError("Unexpected schedule")
    projected = {}
    for key in KEYS:
        observed = t["screens"][key]
        score = inspect(observed["samples"], start=start, end=end, eligible=eligible)
        if score != observed["score"]:
            raise ValueError("Inconsistent display record")
        trace = []
        for i, r in enumerate(rounds):
            row = r["scans"][key]
            calls = row["http"]
            if len(calls) != (
                100 if key == "unlimited" else 10 if key.startswith("item") else 1
            ):
                raise ValueError("Unexpected read count")
            trace.append(
                {
                    "t": row["to"] - base,
                    "items": row["got"],
                    "gets": len(calls),
                    "unchanged": sum(c[0] == 304 for c in calls),
                    "body": sum(c[3] for c in calls),
                    "bytes": sum(sum(c[1:]) for c in calls),
                    "price": r["carts"][key][0]["total"] if key in r["carts"] else None,
                    "active": i in (2, 3),
                    "stale": i != r["edition"],
                    "candidate": bool(row["candidates"]),
                }
            )
        result = (
            "미상"
            if not score["coverage"]
            else "성공"
            if score["confirmed"]
            else {"miss": "누락", "quiet": "무표시"}.get(score["outcome"], "기타")
        )
        projected[key] = {
            "result": result,
            "first": score["brackets"][0]["by"] - start if score["brackets"] else None,
            "trace": trace,
            "carts": sum(r["price"] is not None for r in trace),
            **{
                k: sum(r[k] for r in trace)
                for k in ("gets", "unchanged", "body", "bytes")
            },
        }
    return {
        "kind": kind,
        "position": shift * 10 + 5,
        "duration": end - start,
        "total": rounds[2]["ref"][0]["total"],
        "methods": projected,
    }


def retries():
    d = json.loads(RETRY_REPORT.read_bytes())
    if tuple(tuple(t["spec"]) for t in d["series"]) != RETRIES or d["orders"] != 0:
        raise ValueError("Incomplete retry experiment")
    out = []
    for t in d["series"]:
        before, after, closed = t["rounds"][2:]
        states = {}
        for k in KEYS:
            record = t["screens"][k]
            score = inspect(
                record["samples"],
                start=after["change"][1] - t["base"],
                end=closed["change"][0] - t["base"],
                eligible=t["spec"][0] in {"fixed_key", "per_quote"},
            )
            if record["score"] != score:
                raise ValueError("Unexpected retry score")
            states[k] = [
                before["carts"][k][0]["total"] if k in before["carts"] else None,
                after["carts"][k][0]["total"] if k in after["carts"] else None,
                after["decisions"].get(k, [None])[0],
                "미상"
                if not score["coverage"]
                else "성공"
                if score["confirmed"]
                else {"miss": "누락", "quiet": "무표시"}.get(score["outcome"], "기타"),
                sum(c[0] == 304 for c in after["scans"][k]["http"]),
            ]
        out.append(
            {"kind": t["spec"][0], "position": t["spec"][1] * 10 + 5, "states": states}
        )
    return out


def payload():
    d = json.loads(REPORT.read_bytes())
    if tuple(tuple(t["spec"]) for t in d["series"]) != CASES or d["orders"] != 0:
        raise ValueError("Incomplete evidence or unexpected order")
    h2 = json.loads(h2_prices.REPORT.read_bytes())
    h2_prices.verify(h2)
    return {
        "events": [project(t) for t in d["series"]],
        "retries": retries(),
        "profiles": h2["profiles"],
        "portfolios": h2["portfolios"],
    }


def generate():
    return render(TEMPLATE, "__SWEEP__", payload())


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    data = generate()
    if args.check:
        if OUTPUT.read_bytes() != data:
            raise SystemExit("Rebuild sweep report")
    else:
        OUTPUT.write_bytes(data)

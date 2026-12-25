"""Run the proposed PAO decision fixtures or check an independent receipt count file."""

import argparse
import json
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from .core import LEASE, LIMIT, integer, iso, require
from .demo import offer
from .http import Lab, unique_fields

VECTOR = Path(__file__).resolve().parents[1] / "examples" / "vectors.json"


def blind_suite():
    """Use stable aliases so two runners can compare without sharing answer fields."""
    suite = json.loads(VECTOR.read_text(encoding="utf-8"))
    expected = {
        "match": [2],
        "one-time": [2],
        "last-second": [3],
        "restocked": [2],
        "wrong-then-right": [3],
        "out-of-stock-then-back": [3],
    }
    for case in suite["cases"]:
        case["revisions"] = expected.get(case["id"], [])
        require(len(case["revisions"]) == case["expected"], "inconsistent label")
    withdrawn = [["queue", 650000], ["price", 900000], ["flush"]]
    for kind, steps, versions in [
        ("price", withdrawn, []),
        ("price", [*withdrawn, ["advance", 1], ["price", 699000]], [6]),
        ("restock", [["restock", 710000], ["price", 699000]], [3]),
    ]:
        suite["cases"].append(
            {
                "kind": kind,
                "approved": True,
                "steps": steps,
                "expected": len(versions),
                "revisions": versions,
            }
        )
    # Deterministic reordering. This prevents accidental label use, not deliberate lookup.
    cases = suite["cases"]
    order = [(i * 8 + 5) % len(cases) for i in range(len(cases))]
    require(len(set(order)) == len(cases))
    suite["cases"] = [dict(cases[k], id=f"r{i:03d}") for i, k in enumerate(order, 1)]
    return suite


def without_answers(suite):
    return {
        **suite,
        "cases": [
            {k: c[k] for k in ("id", "approved", "kind", "steps")}
            for c in suite["cases"]
        ],
    }


def execute(fixture, case, *, revisions=False):
    stamp = fixture["clock"]
    require(type(stamp) is str and stamp.endswith("Z"), "expected UTC clock")
    now = [int(datetime.fromisoformat(stamp[:-1] + "+00:00").timestamp())]
    require(now[0] >= 0 and iso(now[0]) == stamp, "expected whole UTC seconds")
    w = fixture["watch"]
    require(
        fixture["profile"] == "pao-offer-watch/0.2"
        and w["merchant"] == "demo"
        and w["sku"] == "Q"
        and w["currency"] == "KRW"
        and integer(w["ttl"])
        and w["ttl"] <= LEASE
        and integer(w["ceiling"]),
        "invalid demo watch",
    )
    require(
        type(case["approved"]) is bool
        and case["kind"] in ("price", "restock")
        and (case["kind"] != "price" or w["ceiling"] < 1_000_000)
        and type(case["steps"]) is list,
        "invalid case",
    )
    with TemporaryDirectory() as tmp, Lab(tmp, clock=lambda: now[0], auto=False) as lab:
        lab.publish(offer(1, stock=case["kind"] != "restock", until=now[0] + 600))
        sid = None
        if case["approved"]:
            sid = lab.watch(
                w["sku"],
                approved=True,
                ceiling=w["ceiling"],
                ttl=w["ttl"],
                kind=case["kind"],
            )
        for version, step in enumerate(case["steps"], 2):
            require(type(step) is list and step, "invalid step")
            op = step[0]
            if op in ("revoke", "flush"):
                require(len(step) == 1, "unexpected step argument")
            else:
                require(len(step) == 2 and integer(step[1], 0), "invalid step argument")
            if op == "advance":
                require(step[1] <= LIMIT - now[0] - 600, "invalid clock advance")
                now[0] += step[1]
            elif op == "revoke":
                if sid is not None:
                    lab.revoke(sid)
            elif op == "flush":
                lab.flush()
            else:
                require(step[1] > 0, "invalid offer total")
                require(
                    op
                    in (
                        "price",
                        "restock",
                        "queue",
                        "expired",
                        "usd",
                        "sibling",
                        "sold",
                    )
                )
                lab.publish(
                    offer(
                        version,
                        step[1],
                        sku="S" if op == "sibling" else w["sku"],
                        currency="USD" if op == "usd" else w["currency"],
                        stock=op != "sold",
                        until=now[0] + (0 if op == "expired" else 600),
                    )
                )
                if op != "queue":
                    lab.flush()
        lab.flush()
        rows = lab.agent.receipts()
        return [r["version"] for r in rows] if revisions else len(rows)


def check(fixture, observed, *, revisions=False):
    key = "revisions" if revisions else "expected"
    expected = {case["id"]: case[key] for case in fixture["cases"]}
    require(
        type(observed) is dict and set(observed) == set(expected),
        "provide exactly one outcome per case",
    )
    if revisions:
        require(
            all(
                type(row) is list and all(integer(v, 2) for v in row)
                for row in observed.values()
            ),
            "outcomes must be arrays of offer revisions",
        )
    else:
        require(
            all(integer(n, 0) for n in observed.values()),
            "outcomes must be non-negative integer receipt counts",
        )
    return sorted(name for name in expected if expected[name] != observed[name])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--compare", type=Path, help="JSON map of case ID to inbox count"
    )
    parser.add_argument(
        "--json", action="store_true", help="print local counts as JSON"
    )
    parser.add_argument(
        "--blind",
        action="store_true",
        help="export 21 unlabeled inputs, or use the 21 cases with --compare or --json",
    )
    parser.add_argument(
        "--revisions",
        action="store_true",
        help="compare receipt version arrays in the 21-case suite",
    )
    args = parser.parse_args()
    if args.revisions and not args.blind:
        parser.error("--revisions requires --blind")
    fixture = (
        blind_suite() if args.blind else json.loads(VECTOR.read_text(encoding="utf-8"))
    )
    if args.blind and not (args.compare or args.json):
        if args.revisions:
            parser.error("choose --json or --compare for revisions")
        print(json.dumps(without_answers(fixture)))
        return 0
    try:
        outcomes = (
            json.loads(
                args.compare.read_text(encoding="utf-8"),
                object_pairs_hook=unique_fields,
            )
            if args.compare
            else {
                case["id"]: execute(fixture, case, revisions=args.revisions)
                for case in fixture["cases"]
            }
        )
        errors = check(fixture, outcomes, revisions=args.revisions)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(outcomes, sort_keys=True))
    elif errors:
        print("Mismatched outcomes", ", ".join(errors))
    else:
        print(
            f"{fixture['profile']} · {len(outcomes)} of {len(outcomes)} decision checks passed"
        )
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())

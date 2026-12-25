"""Run the proposed PAO decision fixtures or check an independent receipt count file."""

import argparse
import json
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from .core import require
from .demo import offer
from .http import Lab, unique_fields

VECTOR = Path(__file__).resolve().parents[1] / "examples" / "vectors.json"


def execute(fixture, case):
    now = [
        int(datetime.fromisoformat(fixture["clock"].replace("Z", "+00:00")).timestamp())
    ]
    w = fixture["watch"]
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
            op = step[0]
            if op == "advance":
                now[0] += step[1]
            elif op == "revoke":
                lab.revoke(sid)
            elif op == "flush":
                lab.flush()
            else:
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
        return len(lab.agent.receipts())


def check(fixture, observed):
    expected = {case["id"]: case["expected"] for case in fixture["cases"]}
    require(
        type(observed) is dict and set(observed) == set(expected),
        "provide exactly one outcome per case",
    )
    require(
        all(type(n) is int and n >= 0 for n in observed.values()),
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
    args = parser.parse_args()
    fixture = json.loads(VECTOR.read_text(encoding="utf-8"))
    try:
        outcomes = (
            json.loads(
                args.compare.read_text(encoding="utf-8"),
                object_pairs_hook=unique_fields,
            )
            if args.compare
            else {case["id"]: execute(fixture, case) for case in fixture["cases"]}
        )
        errors = check(fixture, outcomes)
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

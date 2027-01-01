"""Export only the prices, request costs and verified outcomes for offline replay."""

import argparse
import json
from hashlib import sha256

from . import markup_origin as exp

OUT = exp.live.ROOT / "docs/markup-origin-data.js"


def project(p):
    def lane(m):
        seen = p["seen"].get(m)
        query = p["queries"].get(m)
        return {
            "source": seen["source"] if seen else None,
            "price": seen["unit"] + seen["shipping"] if seen else None,
            "us": query["finish"] - query["start"] if query else None,
            "cart": m in p["carts"],
            "sent": m in p["messages"],
            "hit": m in p["rows"] and p["ack"] < exp.END,
            "log": [
                [r["kind"], r["status"], r["sentBytes"], r["wire"]]
                for r in p["requests"].get(m, [])
            ],
        }

    return {
        "actual": p["probe"]["total"],
        "lanes": {m: lane(m) for m in exp.METHODS},
    }


def http2():
    record = exp.parse(
        exp.measured("first").with_name("markup-origin-h2.json").read_bytes()
    )
    plan = exp.PLAN.with_name("markup-origin-h2-plan.ko.md")
    exp.need(record["plan_sha256"] == sha256(plan.read_bytes()).hexdigest())
    result = {}
    for table in ("default", "zero"):
        for session in ("continuous", "restart"):
            rows = record["profiles"][table][session]
            values = {}
            for method in ("direct", "source"):
                stats = rows[method]
                exp.need(len(stats["visits"]) == 24)
                totals = list(map(sum, zip(*stats["visits"], strict=True)))
                exp.exact(totals, [stats["request"], stats["response"]])
                values[method] = totals
            result[f"{table}-{session}"] = values
    return result


def render():
    result = {
        "limit": exp.LIMIT,
        "primary": list(exp.PRIMARY),
        "runs": {},
        "h2": http2(),
    }
    for run in exp.RUNS:
        data = exp.parse(exp.measured(run).read_bytes())
        exp.audit(run, data)
        result["runs"][run] = {
            case["name"]: [project(p) for p in case["phases"]] for case in data["cases"]
        }
    return "window.OfferOrigin = " + json.dumps(result, separators=(",", ":")) + ";\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    raw = render().encode()
    if args.write:
        OUT.write_bytes(raw)
    exp.need(OUT.read_bytes() == raw)
    print("WooCommerce origin explorer matches both runs")


if __name__ == "__main__":
    main()

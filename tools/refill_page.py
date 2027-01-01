"""Build a network-free comparison of cart recovery experiments."""

import argparse
import json
from collections import Counter
from pathlib import Path

from optional import refill_cost as cost

HERE = Path(__file__).resolve().parent
PAGE = HERE.parent / "docs/refill.ko.html"
CART = "922e3288109ca66d26e8c3ae3c13ef44914b5498358ad31366951cb68bab1a9a"


def cart_sizes():
    # Three Store API JSON requests and responses in a separate shop trial.
    visits = cost.read(HERE.parent / "results/stream-woo.json", CART)
    sizes = Counter(
        sum(v["sent"]) + sum(v["received"])
        for case in visits["cases"]
        for v in case["visits"]
        if not v.get("skipped")
    )
    cost.require(sizes == {5052: 427, 5333: 259})
    return sorted(sizes)


def projection():
    history = cost.read(cost.hist.OUT, cost.hist.PIN)["total"]
    budget = cost.read(cost.OUT, cost.PIN)
    data = {"groups": history["groups"], "beats": budget["heartbeats"], "history": {}}
    data["cart"] = cart_sizes()
    for schedule, risks in history["cases"].items():
        choices = data["history"][schedule] = {}
        for risk, values in risks.items():
            base, rescued = (values["methods"][key] for key in ("adjacent", "refill"))
            row = choices[risk] = {
                k: values[k] for k in ("eligible", "failed", "possible")
            }
            row.update(
                first=base["first"],
                ever=base["ever"],
                attempts=rescued["attempts"],
                delay=base["delayedDays"],
            )
            for mode, scenario in budget["cases"][schedule][risk].items():
                row[mode] = {
                    "difference": scenario["repeatMinusRefill"],
                    "traffic": scenario["traffic"],
                    "opens": {k: values["methods"][k][mode][0] for k in cost.ARMS},
                }
    data["wire"] = [
        {
            k: case[k]
            for k in ("n", "problem", "arm", "sparse", "calls", "links", "total")
        }
        for case in cost.read(cost.WIRE, cost.WIRE_PIN)["cases"]
    ]
    return data


def build():
    source = (HERE / "refill.html").read_text(encoding="utf-8")
    script = (HERE / "refill_ui.js").read_text(encoding="utf-8")
    data = json.dumps(projection(), separators=(",", ":"), sort_keys=True).replace(
        "<", "\\u003c"
    )
    return source.replace("{{DATA}}", data).replace("{{APP}}", script).encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    page = build()
    if args.check:
        if PAGE.read_bytes() != page:
            raise SystemExit("Run python3 -B -m tools.refill_page to rebuild")
    else:
        PAGE.write_bytes(page)
    print("OfferWatch · refill", len(page), "bytes")


if __name__ == "__main__":
    main()

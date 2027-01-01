"""Exercise the installed publisher and discovery API using only blocked local requests."""

import argparse
import json

from tools import sub_page

from .sub_native import MANIFEST, OUT, SHA, lab

RESULT = OUT.with_name("sub-native-relay.json")
TOPIC = "https://merchant.example.invalid/offers/lamp"
HUB = "https://hub.example.invalid/updates"
STEPS = (
    "allow",
    "coupon",
    "delivery",
    "delivery_restore",
    "shipping_coupon",
    "note",
    "other",
    "bounce",
    "coupon_restore",
)


def pages(revision, doc):
    pair = sub_page.links(TOPIC, HUB)
    record = ("LAMP", revision, doc)
    payload = {}
    for mode in ("embedded", "header", "neither"):
        body = sub_page.render(record, pair if mode == "embedded" else None, typed=True)
        header = sub_page.headers(pair) if mode == "header" else ""
        if (
            mode != "neither"
            and sub_page.discover(TOPIC, [header] if header else [], body, HUB) != pair
        ):
            raise ValueError("Page discovery mismatch")
        if sub_page.read_page(body) != record:
            raise ValueError("Unexpected rendered page")
        payload[mode] = {"body": body, "header": header}
    return payload


def run():
    rows = []
    with lab() as ask:
        lamp = ask("seed", items=[{"sku": "LAMP", "price": 110000}])["ids"]["LAMP"]
        plugin = ask("sub", op="enable")
        for op in STEPS:
            print(op, flush=True)
            state = ask("sub", op="relay", step=op)
            if state["doc"] is not None:
                formatted = pages(state["revision"], state["doc"])
                state["ping"] = ask("sub", op="ping", revision=state["revision"])
                state["found"] = ask("sub", op="found", pages=formatted)
                print(state["found"], flush=True)
            cart = ask("rest", id=lamp, coupon="save10")
            rows.append({"op": op, **state, "cart": cart})
        return {
            "plugin": plugin["version"],
            "manifest": MANIFEST,
            "sha256": SHA,
            "versions": ask("versions"),
            "rows": rows,
            "orders": ask("orders")["count"],
        }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    trace = run()
    data = json.dumps(trace, separators=(",", ":"), sort_keys=True) + "\n"
    if args.measure:
        with RESULT.open("x") as file:
            file.write(data)
    elif RESULT.read_text() != data:
        raise ValueError("Publisher and discovery API results changed")

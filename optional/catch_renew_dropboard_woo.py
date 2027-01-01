"""Audit a pinned shop trace and project the adapter's exact UTF-8 snapshot bytes."""

import argparse
import json
import sys
from datetime import date, timedelta
from hashlib import sha256
from statistics import median

from . import catch_renew_dropboard_woo_capture as capture
from .catch_renew_shelfstart_woo import OUT, VERSIONS, check, same

ARCHIVE = "2e1b0c2163be814f421e17c4b80e3239b47b7688b28fed6a944e4488b89701f4"
CSV_PIN = "db7d30e719c06dabdca66829dddcad6a231475d0151accc79b7f01e42b6664b2"
HEADER = "day,shop,sku,price_minor\n"
SKUS = tuple("OW-" + letter for letter in "ABCDEFGH")
OTHER = "OW-Z"
STEPS = [
    "timer",
    "A120",
    "A115",
    "A110",
    "A105",
    "A100",
    "A100",
    "A120",
    "A100",
    "timer",
    "B110",
    "B0",
    "B1",
    "B95",
    "C105!",
    "timer",
    "D100!",
    "D120!",
    "timer",
    "E110",
    "E120",
    "E110",
    "F109",
    "F100",
    "G108",
    "G0",
    "G1",
    "Z105",
    "H120",
    "timer",
]


def csv_row(sku, price, day):
    return f"{day},Lab,{sku},{price}\n"


def encode(revision, current):
    day = date(2026, 1, 1) + timedelta(days=revision)
    return HEADER + "".join(csv_row(k, current[k], day) for k in SKUS if k in current)


def projection(doc):
    chunks = [HEADER]
    for f in doc["shop"]["frames"]:
        if f["read"]:
            chunks.append(f["read"]["csv"].removeprefix(HEADER))
    return "".join(chunks).encode("utf-8")


def clock(t, previous):
    check(type(t) is int and t >= previous, "clock")
    return t


def _checked():
    raw = capture.OUT.read_bytes()
    check(sha256(raw).hexdigest() == ARCHIVE, "archive drift")
    doc = json.loads(raw)
    return doc, audit(doc)


def read():
    return _checked()[0]


def csv_bytes():
    return projection(read())


def verify_cart(c, total, at):
    clock(c["end"], clock(c["begin"], at))
    expected = (
        {"error": OUT}
        if total is None
        else {
            "total_items": str(total),
            "total_fees": "0",
            "total_shipping": None,
            "total_price": str(total),
            "total_tax": "0",
        }
    )
    same(
        [c["status"], c["result"]],
        [400 if total is None else 201, expected],
        "guest basket",
    )
    return c["end"]


def html(x):
    return (
        '<span class="woocommerce-Price-amount amount"><bdi>'
        '<span class="woocommerce-Price-currencySymbol" translate="no" dir="auto">'
        f"&#8361;</span>{x:,}</bdi></span>"
    )


def audit(doc):
    same(doc["sources"], capture.sources(), "source drift")
    store = doc["shop"]
    ids = dict(zip((*SKUS, OTHER), range(10, 19), strict=True))
    same(
        [
            store["versions"],
            store["ids"],
            store["cli"],
            store["badDay"],
            store["close"],
        ],
        [VERSIONS, ids, "WP-CLI 3.0.1", [1, 0], [0, 0, 0]],
        "store context",
    )
    ts = 1
    stock = dict.fromkeys(ids, True)
    prices = dict.fromkeys(ids, 120000)
    observations = []
    revision = 0
    for step, frame in zip(STEPS, store["frames"], strict=True):
        same(frame["step"], step, "edit sequence")
        edit = frame["write"]
        if step == "timer":
            same(edit, None, "timer")
            reason = "timer"
        else:
            check(isinstance(edit, dict), "missing edit")
            sku = "OW-" + step[0]
            value = int(step[1:].rstrip("!"))
            changes = []
            if value in (0, 1):
                stock[sku] = bool(value)
                changes = ["stock_quantity", "stock_status"]
            elif prices[sku] != value * 1000:
                prices[sku] = value * 1000
                changes = ["regular_price", "price"]
            same(edit["changes"], changes, "saved properties")
            ts = clock(edit["begin"], ts)
            same(len(edit["signals"]), int(sku in SKUS), "save callback")
            for tick in edit["signals"]:
                ts = clock(tick, ts)
            ts = clock(edit["end"], ts)
            reason = (
                "other"
                if sku == OTHER
                else ("lost" if step.endswith("!") else "signal")
            )
        current = {sku: prices[sku] for sku in SKUS if stock[sku]}
        observations.append((reason, current))
        result = frame["read"]
        if reason in ("timer", "signal"):
            check(isinstance(result, dict), "missing snapshot")
            same(result["csv"], encode(revision, current), "WP-CLI bytes")
            ts = clock(result["end"], clock(result["begin"], ts))
            revision += 1
        else:
            same(result, None, "missed or unrelated edit")
        ts = clock(frame["listing"]["at"], ts)
        same(
            frame["listing"]["items"],
            {
                sku: [i, str(prices[sku]), stock[sku], True, html(prices[sku])]
                for sku, i in ids.items()
            },
            "Store API and price HTML",
        )
        same(sorted(frame["carts"]), list(SKUS), "cart coverage")
        ts = max(verify_cart(frame["carts"][sku], current.get(sku), ts) for sku in SKUS)
    same(
        store["guards"],
        {
            "fee": [],
            "currency": [],
            "tax": [],
            "shipping": [],
            "hidden": [encode(0, {k: prices[k] for k in SKUS[:-1]})],
        },
        "unsupported profile or SKU",
    )
    csv = projection(doc)
    check(sha256(csv).hexdigest() == CSV_PIN, "aggregate bytes")
    frames = store["frames"]
    cli_ms = [f["read"]["end"] - f["read"]["begin"] for f in frames if f["read"]]
    return {
        "steps": len(observations),
        "approved_signals": sum(
            len(f["write"]["signals"]) for f in frames if f["write"]
        ),
        "same_value": sum(
            1 for f in frames if f["write"] and not f["write"]["changes"]
        ),
        "guest_carts": sum(len(f["carts"]) for f in frames),
        "unavailable": sum(
            1 for f in frames for c in f["carts"].values() if c["status"] == 400
        ),
        "cli_ms": [min(cli_ms), median(cli_ms), max(cli_ms)],
        "replay_110000": {
            name: replay(observations, modes)
            for name, modes in [
                ("timer", {"timer"}),
                ("signal", {"signal"}),
                ("both", {"timer", "signal"}),
                ("all_checkpoints", {"timer", "signal", "lost", "other"}),
            ]
        },
        "revisions": revision,
        "rows": csv.count(b"\n") - 1,
        "bytes": len(csv),
        "sha256": CSV_PIN,
    }


def replay(observations, modes, cap=110000):
    """Score against every guest observation, even when the exporter did not run."""
    prior = {}
    last = {}
    active = {}
    starts = []
    hits = {}
    unsupported = []
    reads = 0
    for point, (reason, current) in enumerate(observations, 1):
        inspect = point == 1 or reason in modes
        for sku in SKUS:
            if sku not in current or current[sku] > cap:
                active.pop(sku, None)
                continue
            if prior.get(sku, 0) > cap:
                active[sku] = point
                starts.append((sku, point))
            if inspect and last.get(sku, 0) > cap:
                if sku in active:
                    hits[(sku, active[sku])] = point
                else:
                    unsupported.append((sku, point))
        if inspect:
            last = current
            reads += 1
        prior = current
    return {
        "reads": reads,
        "opportunities": len(starts),
        "detected": len(hits),
        "on_first_point": sum(start == seen for (_, start), seen in hits.items()),
        "later": [
            (sku, start, seen) for (sku, start), seen in hits.items() if seen > start
        ],
        "missed": [k for k in starts if k not in hits],
        "unsupported": unsupported,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    arg = parser.add_mutually_exclusive_group()
    arg.add_argument(
        "--live",
        action="store_true",
        help="repeat inside the disposable local lab, retaining no new shop files",
    )
    arg.add_argument(
        "--csv",
        action="store_true",
        help="emit the audited snapshot sequence to stdout",
    )
    args = parser.parse_args()
    if args.csv:
        sys.stdout.buffer.write(csv_bytes())
        return
    frozen, summary = _checked()
    if args.live:
        fresh = capture.live()
        summary = audit(fresh)
        same(projection(fresh).decode(), projection(frozen).decode(), "live CSV drift")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()

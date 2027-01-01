"""Offline counterexamples for a quote worker paused across a WooCommerce edit."""

import argparse
import json
import select
import subprocess
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from tools.sale_times import require, unique

from . import rung_store as fixture
from . import stamp_screen as host
from .fold import clock, digest
from .woo import runtime as woo

PLAN = fixture.PLAN.with_name("standby-drift-plan.ko.md")
OUT = fixture.OUT.with_name("standby-drift.json")
PIN = "277bb59b3e2f79021598fc040684470af12ce2cc36683ead402599b1f4875b4f"
MODES = ("idle", "reset", "catalog", "catalogReset")
CASES = (
    "same",
    "feeWithin",
    "feeOver",
    "feeDrop",
    "price",
    "stock",
    "class",
    "otherZone",
)


def scenario(name, mapping):
    require(name in CASES)
    sku = mapping["restock" if name == "stock" else "gain"]
    index = fixture.lab.SKUS.index(sku)
    before, after = (fixture.config(2, mapping) for _ in range(2))
    if name == "feeWithin":
        after["special"] = 300
    elif name == "feeOver":
        after["special"] = 301
    elif name == "feeDrop":
        before["special"] = 301
    elif name == "price":
        after["prices"][index] = 9701
    elif name == "stock":
        after["missing"] = index
    elif name == "class":
        after["members"][index] = False
    elif name == "otherZone":
        after["base"] = 275
    return sku, before, after


def worker_args(root):
    """Instrument only the temporary bootstrap. Leave the stamp_one route intact."""
    directory = woo.HERE.resolve()
    require(
        directory.is_relative_to("/tmp") and directory.name.startswith("ow-voucher-")
    )
    source = (directory / "bootstrap.php").read_text()
    route = "require " + json.dumps(str(Path(host.__file__).with_suffix(".php"))) + ";"
    pause = "require " + json.dumps(str(Path(__file__).with_suffix(".php"))) + ";"
    read = "stream_get_contents(STDIN)"
    require(source.count(route) == 1 and source.count(read) == 1)
    path = directory / "standby-drift.php"
    with path.open("x") as stream:
        stream.write(
            source.replace(read, "fgets(STDIN, 128)").replace(route, pause + route)
        )
    flags = (
        "opcache.enable_cli=1",
        f"opcache.file_cache={root / 'opcache'}",
        "opcache.file_cache_only=1",
        "memory_limit=512M",
        "max_execution_time=30",
        "display_errors=stderr",
        "sendmail_path=/bin/false",
        "allow_url_fopen=0",
        "date.timezone=UTC",
    )
    return [
        *woo.binaries()[2],
        *(x for flag in flags for x in ("-d", flag)),
        path,
        "stamp_one",
    ]


def line(**obj):
    return (json.dumps(obj) + "\n").encode()


@contextmanager
def waiting(args, runtime):
    workers = {}
    try:
        for mode in MODES:
            p = workers[mode] = subprocess.Popen(
                args,
                cwd=runtime["root"],
                env=runtime["env"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
            )
            p.stdin.write(line(mode=mode))
            p.stdin.flush()
        for p in workers.values():
            require(
                select.select([p.stdout], [], [], 30)[0]
                and p.stdout.readline() == b"ready\n"
            )
        yield workers
    finally:
        for p in workers.values():
            if p.poll() is None:
                p.kill()
            p.wait()
            p.stdin.close()
            p.stdout.close()


def quote(p, sku):
    output, _ = p.communicate(line(sku=sku), timeout=30)
    require(p.returncode == 0)
    return json.loads(output, object_pairs_hook=unique)


def session(swapped):
    mapping = fixture.roles(swapped)
    with host.store(fixture) as (ask, _, runtime):
        args = worker_args(runtime["root"])
        shop = {"swapped": swapped, "versions": ask("versions"), "cases": []}
        order = (*MODES, "cold")
        for name in reversed(CASES) if swapped else CASES:
            sku, before, after = scenario(name, mapping)
            require(ask("rung_edit", **before) == {"applied": True})
            case = {"name": name, "sku": sku, "boot": clock(), "quotes": {}}
            with waiting(args, runtime) as workers:
                case["ready"] = clock()
                require(ask("rung_edit", **after) == {"applied": True})
                case["edited"] = clock()
                for mode in reversed(order) if swapped else order:
                    start = clock()
                    cart = (
                        ask("stamp_one", sku=sku)
                        if mode == "cold"
                        else quote(workers[mode], sku)
                    )
                    case["quotes"][mode] = [start, clock(), cart]
            shop["cases"].append(case)
            values = [case["quotes"][m][2]["rows"][0][2] for m in (*MODES, "cold")]
            print(swapped, name, values, flush=True)
        shop["orders"] = ask("orders")["count"]
        return shop


def predicted(sku, config):
    i = fixture.lab.SKUS.index(sku)
    if config["missing"] == i:
        return {
            "rows": [[sku, None, None, None]],
            "rejected": [[sku, 400, "woocommerce_rest_product_out_of_stock"]],
        }
    price = config["prices"][i]
    fee = config["special"] if config["members"][i] else 301
    return {"rows": [[sku, str(price), str(price + fee), str(fee)]], "rejected": []}


def eligible(cart):
    amount = cart["rows"][0][2]
    return amount is not None and int(amount) <= 10000


def summary(data):
    require(data["plan"] == digest(PLAN) and len(data["stores"]) == 2)
    counts = {mode: Counter() for mode in MODES}
    end = 0
    for swapped, shop in zip((False, True), data["stores"], strict=True):
        require(shop["swapped"] is swapped and shop["orders"] == 0)
        for name, case in zip(
            reversed(CASES) if swapped else CASES, shop["cases"], strict=True
        ):
            sku, before, after = scenario(name, fixture.roles(swapped))
            require(name == case["name"] and sku == case["sku"])
            require(end <= case["boot"] < case["ready"] < case["edited"])
            end = case["edited"]
            old = predicted(sku, before)
            ceiling = fixture.upper(int(old["rows"][0][2]), 500)
            cold = case["quotes"]["cold"][2]
            require(cold == predicted(sku, after))
            order = (*MODES, "cold")
            require(set(case["quotes"]) == set(order))
            for mode in reversed(order) if swapped else order:
                start, stop, cart = case["quotes"][mode]
                require(end <= start < stop)
                end = stop
                if mode == "cold":
                    continue
                require(cart in (cold, old))
                c = counts[mode]
                c["n"] += 1
                c["mismatch"] += cart != cold
                c["falsePass"] += eligible(cart) and not eligible(cold)
                c["miss"] += not eligible(cart) and eligible(cold)
                c["wrongAmount"] += eligible(cart) and eligible(cold) and cart != cold
                _, price, amount, _ = cart["rows"][0]
                c["stalePassOldBand"] += (
                    cart != cold
                    and eligible(cart)
                    and old["rows"][0][1] == price
                    and ceiling - 500 < int(amount) <= ceiling
                )
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--measure",
        action="store_true",
        help="Repeat in disposable stores without replacing the pinned record.",
    )
    args = parser.parse_args()
    require(digest(OUT) == PIN)
    recorded = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    counts = summary(recorded)
    require(counts == recorded["summary"])
    if args.measure:
        data = {"plan": digest(PLAN), "stores": [session(False), session(True)]}
        require(summary(data) == counts, "Different mismatch counts in the new stores.")
        for previous, current in zip(recorded["stores"], data["stores"], strict=True):
            for a, b in zip(previous["cases"], current["cases"], strict=True):
                require(
                    all(a["quotes"][mode][2] == b["quotes"][mode][2] for mode in MODES),
                    "A repeated quote differs from the recorded comparison.",
                )
    print(json.dumps(counts, indent=2))


if __name__ == "__main__":
    main()

"""Measure only WooCommerce's private CLI fixture, never a real endpoint."""

import argparse
import importlib.util
import json
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from ..perk_native import ISOLATION, OUT, audit
from . import runtime
from .basket_store import insert

STEPS = [
    "absent",
    "create",
    "allow",
    "cut",
    "caption",
    "minimum",
    "boundary",
    "maximum",
    "both",
    "exclude_sale",
    "allow_sale",
    "regular_only",
    "sale_only",
    "all_items",
    "percent",
    "limit",
    "spent",
    "return",
    "expand",
    "part",
    "last",
    "unlimited",
    "restrict",
    "other",
    "lift",
    "reauthorize",
    "clock",
    "expired",
    "renew",
    "trash",
    "restore",
    "republish",
    "approve_again",
    "delete",
    "replacement",
    "approve_again",
    "withdraw",
    "closed_change",
]

CONTROL = [
    "absent",
    "create",
    "cut",
    "allow",
    "other",
    "rotate",
    "revert",
    "reauthorize",
    "per_person",
    "global",
    "reauthorize",
    "draft",
    "republish",
    "approve_again",
    "other",
    "withdraw",
]


@contextmanager
def lab():
    spec = importlib.util.spec_from_file_location("coupon_probe", runtime.__file__)
    private = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(private)
    with TemporaryDirectory(prefix="ow-perk-native-") as tmp:
        dest = Path(tmp)
        for name in ("fixture", "rest", "patch", "perk_native"):
            shutil.copyfile(runtime.HERE / (name + ".php"), dest / (name + ".php"))
        original = (runtime.HERE / "bootstrap.php").read_text()
        (dest / "bootstrap.php").write_text(
            insert(
                original,
                "if ($role==='rest') {",
                """if ($role==='pn') {
    require __DIR__.'/perk_native.php';
    ow_reply(pn_read($input['op']));
}
""",
            )
        )
        private.HERE = dest
        with private.store(zone="UTC", bytecode=True) as ask:
            yield ask


def run(steps):
    with lab() as ask, ThreadPoolExecutor(2) as pool:
        ids = ask(
            "seed",
            items=[
                {"sku": "DESK", "price": 110000},
                {"sku": "LIGHT", "price": 110000, "regular": 140000},
            ],
            before_coupon=True,
        )["ids"]
        rows = []
        for op in steps:
            started = time.monotonic()
            row = ask("pn", op=op)
            seconds = row.pop("seconds")
            checks = [
                pool.submit(ask, "rest", id=ids[name], coupon="save10")
                for name in ("DESK", "LIGHT")
            ]
            carts = [c.result() for c in checks]
            if op == "clock":
                if seconds < time.monotonic() - started + 1:
                    raise ValueError("Timed boundary uncertain")
                time.sleep(seconds + 1.1)
            elif op == "expired":
                if seconds >= 0:
                    raise ValueError("Early observation")
            elif seconds != 0:
                raise ValueError("Unexpected expiry")
            print(
                op,
                row["topics"],
                row["hooks"],
                (row["event"] or {}).get("action"),
                [r["total"] if r["status"] == "ready" else r["status"] for r in carts],
                flush=True,
            )
            rows.append({"op": op, **row, "quotes": carts})
        return {
            "versions": ask("versions"),
            "orders": ask("orders")["count"],
            "rows": rows,
        }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    flags = cli.add_mutually_exclusive_group(required=True)
    for mode in ("smoke", "measure", "verify"):
        flags.add_argument("--" + mode, action="store_true")
    cli.add_argument("--isolation", action="store_true")
    args = cli.parse_args()
    target = ISOLATION if args.isolation else OUT
    steps = CONTROL if args.isolation else STEPS
    log = run(steps[:5] if args.smoke else steps)
    if not args.smoke:
        audit(log, isolation=args.isolation)
    if args.measure:
        with target.open("x") as dest:
            dest.write(json.dumps(log, separators=(",", ":"), sort_keys=True) + "\n")
    if args.verify and json.dumps(
        json.loads(target.read_bytes()), sort_keys=True
    ) != json.dumps(log, sort_keys=True):
        raise ValueError("Native coupon results changed")

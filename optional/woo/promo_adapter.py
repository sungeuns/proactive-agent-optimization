"""Inspect a local, offline coupon-to-promotion mapper, never a real account."""

import argparse
import hashlib
import importlib.util
import json
import shutil
import zipfile
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from ..promo_adapter import HOLD, OUT, audit, same
from . import runtime
from .basket_store import insert
from .feed_export import PLUGIN, SHA256, VERSION

CASES = [
    "base",
    "free",
    "edited",
    "minimum",
    "maximum",
    "no_min",
    "all",
    "other",
    "excluded",
    "mixed",
    "fixed_product",
    "qty_limit",
    "percent",
    "fraction",
    "nearest",
    "global_cap",
    "spent",
    "person",
    "account",
    "sale",
    "stackable",
    "unset",
    "derived",
    "ended",
    "one_second",
    "deadline",
    "withdrawn",
    "draft",
    "republish",
    "us",
    "gb",
    "sg",
]
MORE = [
    "base",
    "fraction_cross",
    "whole_cross",
    "max_cross",
    "free",
    "rule_changed",
    "rule_restored",
]
TWO = {"max_cross", "base", "fixed_product", "qty_limit", "maximum"}
OTHER = {"base", "all", "other", "excluded", "mixed"}


@contextmanager
def lab(zone):
    spec = importlib.util.spec_from_file_location("promo_lab", runtime.__file__)
    private = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(private)

    def offline(dest):
        runtime.unpack(dest)
        with PLUGIN.open("rb") as fp:
            if hashlib.sha256(fp.read()).hexdigest() != SHA256:
                raise ValueError("Unexpected plugin archive")
            fp.seek(0)
            with zipfile.ZipFile(fp) as archive:
                archive.extractall(dest)

    private.unpack = offline
    with TemporaryDirectory(prefix="ow-promo-") as tmp:
        dest = Path(tmp)
        for name in ("fixture", "rest", "patch", "promo_adapter"):
            shutil.copyfile(runtime.HERE / (name + ".php"), dest / (name + ".php"))
        # Permit a second unit in this isolated fixture only. Keep all cart checks.
        cart = dest / "rest.php"
        script = cart.read_text()
        for old, new in [
            (
                "($input['quantity'] ?? 1) !== 1",
                "!in_array(($input['quantity'] ?? 1), [1,2], true)",
            ),
            ("'quantity' => 1", "'quantity' => ($input['quantity'] ?? 1)"),
            (
                "$cart['items_count'] !== 1",
                "$cart['items_count'] !== ($input['quantity'] ?? 1)",
            ),
            ("['quantity'] !== 1", "['quantity'] !== ($input['quantity'] ?? 1)"),
        ]:
            if script.count(old) != 1:
                raise ValueError("Cart fixture changed")
            script = script.replace(old, new)
        cart.write_text(script)
        (dest / "bootstrap.php").write_text(
            insert(
                (runtime.HERE / "bootstrap.php").read_text(),
                "if ($role==='rest') {",
                """if ($role==='promo') {
    require __DIR__.'/promo_adapter.php';
    ow_reply(pr_run($input['op']));
}
""",
            )
        )
        private.HERE = dest
        with private.store(zone=zone, bytecode=True) as ask:
            yield ask


def run(smoke, holdout):
    result = {"plugin": VERSION, "sha256": SHA256}
    cases = MORE if holdout else CASES
    with lab("Asia/Seoul" if holdout else "UTC") as ask:
        ids = ask(
            "seed",
            items=[
                {"sku": "LAMP", "price": 110000, "regular": 140000},
                {"sku": "OTHER", "price": 110000},
            ],
        )["ids"]
        records = {}
        for key in cases[:2] if smoke else cases:
            record = ask("promo", op=key)
            if key not in ("us", "gb", "sg"):
                record["cart"] = ask("rest", id=ids["LAMP"], coupon="save10")
            if key in TWO:
                record["pair"] = ask(
                    "rest", id=ids["LAMP"], coupon="save10", quantity=2
                )
            if key in OTHER:
                record["other"] = ask("rest", id=ids["OTHER"], coupon="save10")
            print(
                key,
                record["support"],
                record["country_supported"],
                record["promo"] == records.get("base", {}).get("promo"),
                [
                    (record[t]["status"], record[t]["total"])
                    for t in ("cart", "pair", "other")
                    if t in record
                ],
                flush=True,
            )
            records[key] = record
        result.update(
            rows=records, versions=ask("versions"), orders=ask("orders")["count"]
        )
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    for action in ("smoke", "measure", "verify"):
        mode.add_argument("--" + action, action="store_true")
    cli.add_argument("--holdout", action="store_true")
    args = cli.parse_args()
    log = run(args.smoke, args.holdout)
    if not args.smoke:
        audit(log, seoul=args.holdout)
    target = HOLD if args.holdout else OUT
    if args.measure:
        with target.open("x") as dest:
            dest.write(json.dumps(log, separators=(",", ":"), sort_keys=True) + "\n")
    if args.verify and not same(json.loads(target.read_bytes()), log):
        raise ValueError("Unexpected promotion mapping")

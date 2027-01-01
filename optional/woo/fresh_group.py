"""Measure only a disposable WooCommerce installation. No remote destinations."""

import argparse
import importlib.util
import json
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from ..fresh_group import OUT, SIZES
from . import runtime
from .basket_store import insert


@contextmanager
def lab():
    spec = importlib.util.spec_from_file_location("fresh_lab", runtime.__file__)
    private = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(private)
    with TemporaryDirectory(prefix="ow-fg-") as tmp:
        dest = Path(tmp)
        for name in (
            "fixture",
            "patch",
            "rest",
            "variant_catalog",
            "fresh_group",
            "terms_signal",
        ):
            shutil.copyfile(runtime.HERE / (name + ".php"), dest / (name + ".php"))
        origin = (runtime.HERE / "bootstrap.php").read_text()
        (dest / "bootstrap.php").write_text(
            insert(
                origin,
                "if ($role==='rest') {",
                """if ($role==='fg') {
    require __DIR__.'/fresh_group.php';
    ow_reply(fg_meter($input));
}
""",
            )
        )
        private.HERE = dest
        with private.store(zone="UTC", bytecode=True) as ask:
            yield ask


FIELDS = "id,parent,type,sku,prices.price,prices.currency_code,prices.currency_minor_unit,is_in_stock,is_purchasable,is_on_backorder,on_sale"


def study(ask, n, item, other):
    parent = item["parent"]
    ids = list(item["ids"].values())
    one, last = ids[1], ids[-1]
    groups = {"type": "variation", "parent": str(parent)}
    order = {"orderby": "id", "order": "asc", "per_page": 100}
    args = groups | order | {"_fields": FIELDS}
    pair = args | {"include": f"{one},{last}"}
    price = args | {"orderby": "price"}

    def get(params, index=0):
        return ask("fg", op="read", size=n, id=index, args=params)

    def pages(params, start=1):
        first = get(params | {"page": start})
        return [first] + [
            get(params | {"page": i}) for i in range(start + 1, first["pages"] + 1)
        ]

    def direct(key):
        return get({"_fields": FIELDS}, key)

    def cart(key):
        return ask("rest", id=parent, variation_id=key, coupon="save10")

    ask("fg", op="reset", size=n)
    before = {
        "group": pages(args),
        "price": get(price | {"page": 1}),
        "quote": cart(last),
    }
    ask("fg", op="change", size=n, stage="sale")
    after = {
        "price": pages(price, 2) if n > 100 else [],
        "group": pages(args),
        "full": pages(groups | order),
        "pair": get(pair),
        "subset": get(args | {"include": f"{one},{last},{other}"}),
        "summary": get({}, parent),
        "default": get(groups | {"_fields": FIELDS}),
        "bound": pages(args | {"max_price": "110000"}),
        "large": get(args | {"per_page": 101}),
        "control": [cart(one), cart(last)],
    }
    print(
        "ready",
        n,
        "bound",
        len(after["bound"][0]["rows"]),
        "first",
        after["group"][0]["queries"],
        flush=True,
    )
    after["direct"] = [direct(key) for key in ids]
    record = {"size": n, "parent": parent, "ids": ids, "before": before, "after": after}
    if n > 100:
        ask("fg", op="first", size=n)
        record["changed"] = {
            "tail": pages(args, 2),
            "group": pages(args),
            "first": direct(ids[0]),
        }
    ask("fg", op="change", size=n, stage="hidden")
    record["hidden"] = {
        "group": pages(args),
        "pair": get(pair),
        "direct": direct(last),
        "quote": cart(last),
    }
    print("done", n, flush=True)
    return record


def run(smoke):
    sizes = (4, 31) if smoke else SIZES
    with lab() as ask:
        answer = {"versions": ask("versions"), "groups": []}
        ask("seed", items=[], before_coupon=True)
        fixtures = {n: ask("fg", op="create", size=n) for n in sizes}
        for i, n in enumerate(sizes):
            other = fixtures[sizes[i - 1]]["ids"]["1"]
            answer["groups"].append(study(ask, n, fixtures[n], other))
        answer["orders"] = ask("orders")
        return answer


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    kind = cli.add_mutually_exclusive_group(required=True)
    for flag in ("smoke", "measure", "verify"):
        kind.add_argument("--" + flag, action="store_true")
    chosen = cli.parse_args()
    if chosen.measure and OUT.exists():
        cli.error("Measurement exists already. Use --verify.")
    data = run(chosen.smoke)
    if chosen.measure:
        with OUT.open("x") as f:
            f.write(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")
    if chosen.verify:
        from ..fresh_group import reproduce

        reproduce(data, json.loads(OUT.read_bytes()))

"""Fixed two-miss timeline from local WooCommerce, WP-CLI and independent carts."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
from unittest.mock import patch

from tools.sale_times import require

from . import bounds_store, meter_probe

OUT = meter_probe.OUT.with_name("rejoin-store.json")
PIN = "b112d42ff31d2c767477f8b4cd4b383b0211c8bf02faa9095ae5eb9a45f43fce"
SKUS = tuple(f"A{i}" for i in range(5))
STEPS = 8

# The shared pwindow writer accepts prices starting at 94,000. Keep its
# contract intact. Only this isolated fixture needs the 93,000 sale on A1.
SALE = """if ($role === 'rejoin_sale') {
    require_once __DIR__.'/patch.php';
    offerwatch_patch_guard();
    if (!WP_HTTP_BLOCK_EXTERNAL || wp_get_environment_type() !== 'local'
        || get_current_user_id() !== 0 || !get_option('ow_methods')) exit(1);
    $p = wc_get_product(11);
    if (!$p || $p->get_sku() !== 'A1' || $p->get_regular_price() !== '110000'
        || $p->get_price() !== '96000' || !$p->is_in_stock()) exit(1);
    $p->set_sale_price('93000');
    $p->set_price('93000');
    ow_reply(['id'=>$p->save()]);
}
"""


@contextmanager
def store():
    lab = bounds_store.lab
    with patch.object(lab, "HOOK", SALE + lab.HOOK), meter_probe.store() as context:
        yield context


def items(step):
    require(type(step) is int and 0 <= step < STEPS)
    prices = [97000, 93000 if step == 3 else 96000, 95000, 97000, 98000]
    return [
        {
            "sku": sku,
            "price": 110000 if step in (0, 7) else price,
            "stock": not (step == 4 and sku == "A3"),
        }
        for sku, price in zip(SKUS, prices, strict=True)
    ]


def apply(ask, ids, cli, step):
    """Set only the local fixture, then read the public HTML and seller view."""
    batch = items(step)
    numbers = [ids[sku] for sku in SKUS]
    require(numbers == meter_probe.IDS)
    cost = 6000 if step == 3 else 3000
    policy = ask("terms", cost=cost, threshold=100000)
    require(policy == {"fee": cost, "minimum": 100000, "before_coupon": False})
    baseline = items(2) if step == 3 else batch
    require(ask("pwindow", items=baseline, write=True) == {"saved": len(SKUS)})
    if step == 3:
        require(ask("rejoin_sale") == {"id": ids["A1"]})
    public = ask("bounds", panel="A")
    require((public["status"], public["pages"], public["total"]) == (200, 1, 5))
    meter = cli(numbers)
    require(meter == {"fee": cost, "threshold": 100000, "products": public["products"]})
    return {"meter": meter, "html": public["html"]}


def carts(ask, ids):
    """Use one separate guest cart per product, even when it is out of stock."""
    with ThreadPoolExecutor(len(SKUS)) as pool:
        jobs = {sku: pool.submit(ask, "rest", id=ids[sku]) for sku in SKUS}
        return {sku: job.result() for sku, job in jobs.items()}


def capture():
    with store() as (ask, ids, cli):
        data = {"versions": ask("versions"), "rows": []}
        for step in range(STEPS):
            row = apply(ask, ids, cli, step)
            row["carts"] = carts(ask, ids)
            data["rows"].append(row)
        data["orders"] = ask("orders")["count"]
        return data


def check(data):
    require(set(data) == {"rows", "versions", "orders"})
    require(
        data["versions"]["wordpress"] == "7.2"
        and data["versions"]["woocommerce"] == "11.4.1"
        and data["orders"] == 0
        and len(data["rows"]) == STEPS
    )
    eligible = []
    first = dict.fromkeys(SKUS)
    for step, row in enumerate(data["rows"]):
        require(set(row) == {"meter", "html", "carts"})
        meter = row["meter"]
        require(
            set(meter) == {"fee", "threshold", "products"}
            and meter["fee"] == (6000 if step == 3 else 3000)
            and meter["threshold"] == 100000
            and set(row["html"]) == set(row["carts"]) == set(SKUS)
            and len(meter["products"]) == len(SKUS)
        )
        ready = []
        for i, item in enumerate(items(step)):
            sku = item["sku"]
            product = meter["products"][i]
            receipt = row["carts"][sku]
            bounds_store.check_item(
                "A", i, item, product, row["html"][sku], receipt, meter["fee"]
            )
            if (
                receipt["status"] == "ready"
                and receipt["total"] - receipt["shipping"] <= 97000
                and receipt["total"] <= 100000
            ):
                ready.append(sku)
                if step >= 3 and first[sku] is None:
                    first[sku] = step
        eligible.append(ready)
    four = list(SKUS[:4])
    require(eligible == [[], four, four, ["A1"], four[:3], four, four, []])
    require(list(first.values()) == [4, 3, 4, 5, None])
    return {"eligible": eligible, "first": first}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--capture", action="store_true")
    mode.add_argument("--repeat", action="store_true")
    args = parser.parse_args()
    if args.capture or args.repeat:
        require(not args.capture or not OUT.exists())
        data = capture()
        check(data)
        encoded = (json.dumps(data, separators=(",", ":")) + "\n").encode()
        if args.capture:
            with OUT.open("xb") as file:
                file.write(encoded)
        else:
            require(encoded == OUT.read_bytes())
    raw = OUT.read_bytes()
    digest = sha256(raw).hexdigest()
    if not args.capture:
        require(digest == PIN)
    print(digest, check(json.loads(raw)))


if __name__ == "__main__":
    main()

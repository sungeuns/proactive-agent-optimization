"""Private WooCommerce fixture and offline Web Data Commons evidence check."""

import argparse
import json
import shutil
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from itertools import groupby
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools.sale_times import require

from . import postage_source as archive
from .woo import runtime
from .woo.basket_store import insert

OUT = runtime.ROOT / "results/splitfare-source.json"
PIN = "601731101ab74758ea09116b5931dec47427bc192b62986254dbae633cb875d6"
PRICE = 110000
FEES = {"04524": 2000, "48058": 8000, "63122": 15000}
DISCOUNTS = (0, 2000, 5000, 10000, 11000, 14000, 18000)
SCENES = ("base", "lower", "higher", "before", "class", "tax", "exception")

# Only inserted in the disposable copy of the local CLI bootstrap.
SETTINGS = r"""
if ($role === 'splitfare') {
    require_once __DIR__.'/patch.php';
    offerwatch_patch_guard();
    if (!WP_HTTP_BLOCK_EXTERNAL || get_current_user_id() !== 0 || !get_option('ow_methods')
        || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0
        || get_option('woocommerce_shipping_hide_rates_when_free') !== 'yes') {
        throw new RuntimeException('Expected private KRW fixture');
    }
    $mode = $input['mode'];
    $rates = ['04524'=>2000, '48058'=>8000, '63122'=>15000];
    $p = wc_get_product(wc_get_product_id_by_sku('UTC'));
    if (!$p || !$p->is_type('simple') || (int)$p->get_price()!==110000 ||
        !in_array($mode,['base','lower','higher','before','class','tax','exception'],true))
        throw new RuntimeException('Invalid fixture');
    $init = $mode==='base';
    if ($init) {
        if (count(WC_Shipping_Zones::get_zones())!==1) throw new RuntimeException('Expected single zone');
        $term = wp_insert_term('Lab bulky','product_shipping_class',['slug'=>'sf-bulky']);
        if (is_wp_error($term)) throw new RuntimeException('Class not created');
    }
    $class = (int)get_term_by('slug','sf-bulky','product_shipping_class')->term_id;
    if (!$class) throw new RuntimeException('Missing class');
    $p->set_tax_status($mode==='tax' ? 'taxable':'none');
    $p->set_shipping_class_id($mode==='class' ? $class:0);
    $p->save();
    $minimum = $mode==='lower' ? 99000 : ($mode==='higher' ? 105000 : 100000);
    foreach ([2000,5000,10000,11000,14000,18000] as $amount) {
        $code='sf'.$amount;
        $coupon = $init ? new WC_Coupon() : new WC_Coupon($code);
        if (!$init && !$coupon->get_id()) throw new RuntimeException('Coupon missing');
        $coupon->set_code($code);
        $coupon->set_discount_type('fixed_cart');
        $coupon->set_amount($amount);
        $coupon->set_individual_use(true);
        $coupon->set_free_shipping($amount===11000 && $mode==='exception');
        $coupon->save();
    }
    $zones = get_option('ow_splitfare',[]);
    foreach ($rates as $pc=>$fee) {
        if ($init) {
            $zone = $pc==='04524'
                ? WC_Shipping_Zones::get_zone_by('instance_id',get_option('ow_methods')['flat_rate'])
                : new WC_Shipping_Zone();
            if (!$zone->get_id()) {
                $zone->set_zone_name('Synthetic '.$fee);
                $zone->add_location('KR','country');
            }
            $zone->add_location((string)$pc,'postcode');
            $zone->save();
            if ($pc!=='04524') foreach (['free_shipping','flat_rate'] as $kind)
                if (!$zone->add_shipping_method($kind)) throw new RuntimeException('Missing method');
            $zones[$pc]=$zone->get_id();
        }
        $zone = new WC_Shipping_Zone($zones[$pc]);
        $methods = $zone->get_shipping_methods(true);
        if (count($methods)!==2) throw new RuntimeException('Method count');
        foreach ($methods as $method) {
            $terms = $method->id==='flat_rate'
                ? ['title'=>'Paid','cost'=>(string)$fee,'tax_status'=>'none','type'=>'order',
                   'class_cost_'.$class=>'9000']
                : ['title'=>'Free','requires'=>$mode==='exception'?'either':'min_amount',
                   'min_amount'=>(string)$minimum,'ignore_discounts'=>$mode==='before'?'yes':'no'];
            update_option($method->get_instance_option_key(), $terms);
        }
    }
    if ($init) update_option('ow_splitfare',$zones);
    WC_Cache_Helper::get_transient_version('shipping',true);
    foreach ($rates as $pc=>$fee) {
        $zone=WC_Shipping_Zones::get_zone_matching_package(['destination'=>[
            'country'=>'KR','state'=>'','postcode'=>(string)$pc]]);
        if ($zone->get_id()!==$zones[$pc]) throw new RuntimeException('Zone not selected');
    }
    ow_reply(['zones'=>count(array_unique($zones)),'minimum'=>$minimum]);
}
"""


@contextmanager
def lab():
    with TemporaryDirectory(prefix="ow-splitfare-") as tmp:
        temp = Path(tmp)
        for name in ("fixture.php", "patch.php"):
            shutil.copyfile(runtime.HERE / name, temp / name)
        source = (runtime.HERE / "bootstrap.php").read_text()
        (temp / "bootstrap.php").write_text(
            insert(source, "if ($role==='rest') {", SETTINGS)
        )
        rest = (runtime.HERE / "rest.php").read_text()
        for old, new in [
            ("['JP', '1000001', 'JP13']", "['KR', '48058', ''], ['KR', '63122', '']"),
            ("'one', 'save10'", ", ".join(repr("sf" + str(x)) for x in DISCOUNTS[1:])),
        ]:
            require(rest.count(old) == (1 if "JP" in old else 2))
            rest = rest.replace(old, new)
        (temp / "rest.php").write_text(rest)
        with patch.object(runtime, "HERE", temp), runtime.store(bytecode=True) as ask:
            yield ask


def capture():
    with lab() as ask, ThreadPoolExecutor(2) as pool:
        pid = ask("seed", items=[{"sku": "UTC", "price": PRICE}])["ids"]["UTC"]
        data = {"versions": ask("versions"), "scenes": {}}
        for mode in SCENES:
            terms = ask("splitfare", mode=mode)
            require(terms == {"zones": 3, "minimum": minimum(mode)})
            tasks = [
                pool.submit(
                    ask, "rest", id=pid, postcode=pc, coupon="sf" + str(d) if d else ""
                )
                for pc in FEES
                for d in DISCOUNTS
            ]
            rows = []
            for i, future in enumerate(tasks):
                r = future.result()
                d = DISCOUNTS[i % len(DISCOUNTS)]
                require(
                    r["status"] == "ready"
                    and r["sku"] == "UTC"
                    and r["currency"] == "KRW"
                    and r["decimals"] == 0
                    and r["count"] == 1
                    and r["coupon_applied"] == bool(d)
                    and r["discount"] == d
                )
                rows.append([r["shipping"], r["tax"], r["total"]])
            data["scenes"][mode] = rows
            print(mode, [r[-1] for r in rows], flush=True)
        data["orders"] = ask("orders")["count"]
        require(data["orders"] == 0)
        return data


def minimum(mode):
    return {"lower": 99000, "higher": 105000}.get(mode, 100000)


def scan_page(rows):
    web = archive.web
    nodes = defaultdict(lambda: defaultdict(set))
    products, offers = set(), set()
    for _, s, k, v in rows:
        if k == web.TYPE:
            if web.TERMS.get(v) == "Product":
                products.add(s)
            elif web.TERMS.get(v) == "Offer":
                offers.add(s)
        else:
            key = web.TERMS.get(k) or archive.term(k)
            nodes[s][key].add(v)
    counts = Counter()
    for p in products:
        for o in offers.intersection(nodes[p]["offers"]):
            counts["links"] += 1
            detail = nodes[o]["shippingDetails"]
            if not detail:
                continue
            counts["details"] += 1
            counts["multi"] += len(detail) >= 2
            rates = {r for d in detail for r in nodes[d]["shippingRate"]}
            destinations = {r for d in detail for r in nodes[d]["shippingDestination"]}
            values = {v for r in rates for v in nodes[r]["value"]}
            places = {
                (k, v)
                for r in destinations
                for k in ("addressRegion", "postalCode", "postalCodeRange")
                for v in nodes[r][k]
            }
            limits = any(
                nodes[r][k]
                for r in detail | rates
                for k in (
                    "eligibleTransactionVolume",
                    "orderValue",
                    "freeShippingThreshold",
                )
            )
            counts["at_least_two_values"] += len(values) >= 2
            counts["region_hint"] += bool(places)
            counts["at_least_two_places"] += len(places) >= 2
            counts["order_hint"] += limits
            counts["joint"] += limits and len(places) >= 2 and len(values) >= 2
    return counts


def scan():
    web = archive.web
    source = json.loads(archive.read(web.REPORT, archive.PINS[web.REPORT]))
    counts = Counter()
    for shard in source["shards"]:
        data = archive.read(web.SOURCES / f"part_{shard['part']}.gz", shard["sha256"])
        last = None
        for i, (_, rows) in enumerate(groupby(web.quads(data), key=lambda r: r[0])):
            if last:
                counts.update(last)
            if i:
                last = scan_page(rows)
    require(counts["links"] == 128576 and counts["details"] == 265)
    return dict(counts)


def exempt(mode, amount):
    return (
        mode == "before"
        or PRICE - amount >= minimum(mode)
        or (mode == "exception" and amount == 11000)
    )


def reference(mode, fee, d):
    subtotal = PRICE - d
    shipping = 0 if exempt(mode, d) else fee + 9000 * (mode == "class")
    tax = subtotal // 10 if mode == "tax" else 0
    return [shipping, tax, subtotal + shipping + tax]


def choose(mode, amounts, k, *, by_rule=False):
    keep = {0}
    for free in (False, True):
        group = [
            d
            for d in amounts
            if d
            and (exempt(mode, d) if by_rule else PRICE - d >= minimum(mode)) == free
        ]
        keep.update(sorted(group, reverse=True)[:k])
    return keep


def policies(mode, first):
    return {
        "cheapest_two": {0, *sorted(DISCOUNTS[1:], key=lambda d: first[d])[:2]},
        "base_one_each": choose("base", DISCOUNTS, 1),
        "base_two_each": choose("base", DISCOUNTS, 2),
        "update_minimum": choose(mode, DISCOUNTS, 2),
        "update_rule": choose(mode, DISCOUNTS, 2, by_rule=True),
    }


def table(rows, index):
    n = len(DISCOUNTS)
    return {
        d: r[2]
        for d, r in zip(DISCOUNTS, rows[index * n : (index + 1) * n], strict=True)
    }


def evaluate(kept, rows, exclusions):
    losses = []
    for i in range(len(FEES)):
        totals = table(rows, i)
        for blocked in exclusions:
            usable = set(totals) - {blocked}
            losses.append(
                min(totals[d] for d in kept & usable) - min(totals[d] for d in usable)
            )
    return {
        "tested": len(losses),
        "missed": sum(x > 0 for x in losses),
        "max_gap": max(losses),
    }


def summarize(capture):
    require(capture["orders"] == 0)
    versions = capture["versions"]
    require(versions["woocommerce"] == "11.4.1" and versions["wordpress"] == "7.2")
    source = capture["scenes"]
    require(set(source) == set(SCENES))
    first = table(source["base"], 0)
    result = {}
    for mode in SCENES:
        rows = source[mode]
        expected = [reference(mode, f, d) for f in FEES.values() for d in DISCOUNTS]
        require(rows == expected, "Coupon or zone rules differ from fixture")
        comparisons = {}
        for name, kept in policies(mode, first).items():
            comparisons[name] = {
                "all": evaluate(kept, rows, [None]),
                "exclude": evaluate(kept, rows, DISCOUNTS[1:]),
            }
        result[mode] = {
            "compared": comparisons,
            "best": [min(table(rows, i).values()) for i in range(3)],
            "wrong_flat": [
                sum(a[k] != b[k] for a, b in zip(rows, source["base"], strict=True))
                for k in (0, 2)
            ],
        }
    return result


def package(carts, web):
    return {
        "woocommerce": carts,
        "wdc": web,
        "summary": summarize(carts),
        "web_pin": archive.PINS[archive.web.REPORT],
        "packages": runtime.PACKAGES,
        "discounts": list(DISCOUNTS),
        "fees": list(FEES.values()),
        "price": PRICE,
    }


def verify(data):
    require(data == package(data["woocommerce"], data["wdc"]))
    require(data["wdc"]["links"] == 128576 and data["wdc"]["details"] == 265)
    require(all(0 <= n <= 265 for key, n in data["wdc"].items() if key != "links"))
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--archive", action="store_true")
    mode.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    data = verify(json.loads(archive.read(OUT, PIN)))
    if args.archive:
        require(data["wdc"] == scan())
    if args.measure:
        carts = capture()
        require(
            carts["scenes"] == data["woocommerce"]["scenes"]
            and summarize(carts) == data["summary"]
        )
    print("Splitfare verified", len(SCENES) * len(FEES) * len(DISCOUNTS), "guest carts")


if __name__ == "__main__":
    main()

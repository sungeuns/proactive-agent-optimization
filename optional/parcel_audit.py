"""Test two local KR guest estimates before publication, including a later fee change."""

import argparse
import json
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from tools.delivery_check import verdict
from tools.sale_times import require

from . import parcel_woo as wc

OUT = wc.REPORT.with_name("parcel-audit.json")
# Keep selected, identity and monetary fields from the genuine Store API response.
# Nothing in this fixture accepts customer input, creates an order, or contacts a live host.
HOOK = r"""
if ($role==='parcel' && ($input['op']??null)==='cart') {
    if (in_array($input['postal'], $input['surcharge_at']??[], true)) {
        $GLOBALS['wp_filter']['woocommerce_cart_calculate_fees'][11][]=[
            'accepted_args'=>1,'function'=>static function($cart){
                $cart->add_fee('Local packaging',5000,false);
            }];
    }
    $GLOBALS['wp_filter']['rest_request_after_callbacks'][900][]=[
        'accepted_args'=>3,'function'=>static function($res,$handler,$req) {
        if ($req->get_route()==='/wc/store/v1/cart/add-item' && !is_wp_error($res) && in_array($res->get_status(),[200,201],true)) {
            $data=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
            if (($data['shipping_address']['country']??null)!=='KR'||!empty($data['errors'])
                || $data['coupons']!==[] || $data['items_count']!==1) exit(1);
            $keep=static fn($x,$a)=>array_intersect_key($x,array_flip($a));
            $safe=$keep($data,['items_count','needs_shipping','has_calculated_shipping','totals','coupons','errors']);
            $safe['items']=[$keep($data['items'][0],['id','sku','quantity'])];
            $safe['shipping_address']=['country'=>'KR'];
            $safe['shipping_rates']=[];
            foreach ($data['shipping_rates'] as $part) {
                $rates=[];
                foreach ($part['shipping_rates'] as $r) $rates[]=$keep($r,['selected','price']);
                $safe['shipping_rates'][]=['shipping_rates'=>$rates];
            }
            if (!in_array($data['shipping_address']['postcode'],['04524','99999'],true)) exit(1);
            file_put_contents(getenv('OW_LAB').'/audit-'.$data['shipping_address']['postcode'].'.json',wp_json_encode($safe));
        }
        return $res;
    }];
}
if ($role==='parcel_audit') {
    $rows=[];
    foreach (['04524','99999'] as $postal) {
        $path=$dir.'/audit-'.$postal.'.json';
        if (!is_file($path)) exit(1);
        $rows[]=json_decode(file_get_contents($path),true,64,JSON_THROW_ON_ERROR);
        unlink($path);
    }
    echo json_encode(['rows'=>$rows]);
    exit;
}
"""
CONTROL = "04524"
SECOND = "99999"


def cases():
    for name, spec in wc.scenarios(int(time.time())):
        if name in {
            "registered",
            "price_drop",
            "shipping_drop",
            "below_by_one",
            "at_budget",
            "over_by_one",
            "flat_only",
            "free_only",
            "free_hidden",
            "cart_fee",
            "sale_paid",
            "sale_free",
        }:
            yield name, spec, []
        if name == "sale_free":
            break
    for name, where in (("postal_fee", [SECOND]), ("both_samples", [CONTROL, SECOND])):
        yield name, wc.conditions(methods=[1000]), where


def product(row):
    return [row["view"] | {"extensions": {"offerwatch-delivery": row["delivery"]}}]


def collect():
    with (
        patch.object(wc, "LOAD", wc.LOAD + HOOK),
        wc.shop() as ask,
        ThreadPoolExecutor(max_workers=2) as pool,
    ):
        seed = ask("parcel", op="setup")
        auth = {
            "profile": wc.PROFILE,
            "until": seed["start"] + 3600,
            "items": {str(seed["id"]): "OW-PARCEL"},
        }
        tests = {}
        for name, spec, where in cases():
            ask("parcel", op="set", spec=spec, approval=auth)
            marker = secrets.token_hex(16)
            proposal = product(ask("parcel", op="read", approval=auth, check=marker))
            jobs = [
                pool.submit(
                    ask,
                    "parcel",
                    op="cart",
                    approval=auth,
                    postal=v,
                    surcharge_at=where,
                )
                for v in (CONTROL, SECOND)
            ]
            for job in jobs:
                job.result()
            sample = ask("parcel_audit")["rows"]
            now = int(time.time())
            checks = [verdict(proposal, q, marker, now) for q in sample]
            print(name, checks, flush=True)
            ok = checks == ["sample_matches"] * 2
            selected = auth if ok else auth | {"items": {}}
            after = ask(
                "parcel", op="read", approval=selected, check=secrets.token_hex(16)
            )
            tests[name] = {
                "at": now,
                "product": proposal,
                "sample": sample,
                "marker": marker,
                "after": after["delivery"],
            }
            if name == "at_budget":
                require(ok)
                # A merchant plugin starts charging only after the check. Reuse neither cart.
                for postal in (CONTROL, SECOND):
                    ask(
                        "parcel",
                        op="cart",
                        postal=postal,
                        approval=auth,
                        surcharge_at=[SECOND],
                    )
                later = ask("parcel_audit")["rows"]
                new_marker = secrets.token_hex(16)
                new_product = product(
                    ask("parcel", op="read", approval=auth, check=new_marker)
                )
                stamp = int(time.time())
                repeat = [verdict(new_product, q, new_marker, stamp) for q in later]
                require(repeat == ["sample_matches", "extras"])
                revoked = ask(
                    "parcel",
                    op="read",
                    approval=auth | {"items": {}},
                    check=secrets.token_hex(16),
                )
                tests[name]["later"] = {
                    "sample": later,
                    "at": stamp,
                    "marker": new_marker,
                    "product": new_product,
                    "after": revoked["delivery"],
                }
        return {"tests": tests, "orders": ask("orders")["count"]}


def assess(data):
    require(len(data["tests"]) == 14 and data["orders"] == 0)
    result = {}
    for name, test in data["tests"].items():
        public = test["product"]
        pair = test["sample"]
        codes = [verdict(public, q, test["marker"], test["at"]) for q in pair]
        if name == "postal_fee":
            require(codes == ["sample_matches", "extras"])
        elif name in ("cart_fee", "both_samples"):
            require(codes == ["extras", "extras"])
        else:
            require(codes == ["sample_matches"] * 2)
        allowed = codes == ["sample_matches"] * 2
        require(bool(test["after"]) == allowed)
        original = public[0]["extensions"]["offerwatch-delivery"]
        if allowed:
            require(
                all(
                    original[k] == test["after"][k]
                    for k in ("id", "sku", "unit", "shipping", "total", "until")
                )
            )
        result[name] = {
            "check": codes,
            "published": allowed,
            "carts": [int(q["totals"]["total_price"]) for q in pair],
            "offered": original["total"],
        }
    later = data["tests"]["at_budget"]["later"]
    require(not later["after"])
    require(later["product"][0]["extensions"]["offerwatch-delivery"]["total"] == 100000)
    require(
        [
            verdict(later["product"], c, later["marker"], later["at"])
            for c in later["sample"]
        ]
        == ["sample_matches", "extras"]
    )
    require(
        [int(c["totals"]["total_price"]) for c in later["sample"]] == [100000, 105000]
    )
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    options = cli.parse_args()
    report = collect() if options.measure else json.loads(OUT.read_bytes())
    print(assess(report))
    if options.measure:
        OUT.write_text(
            json.dumps(report, separators=(",", ":"), ensure_ascii=False) + "\n"
        )

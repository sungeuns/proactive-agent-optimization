"""Verify the local WooCommerce import without storing response bodies or identifiers."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tests.test_catch_renew_twinbell_woo import APP as TWIN_PHP
from tests.test_catch_renew_twinbell_woo import LOCAL, ROOT, SEED
from tools import offerwatch_renew_lotbell as lot
from tools import offerwatch_renew_lotbell_import as shop

APP = ROOT / "tools/offerwatch_renew_lotbell_import.py"
LABELS = ["OW-Q", "OW-S"]
FILES = ["product.json", "q.json", "s.json", "stock.json"]
ASSERTION = "--parent-only"
# The commercial extension is not installed. Only five fields are simulated.
CONTROLLERS = (
    LOCAL
    + rf"require_once {json.dumps(str(TWIN_PHP))};"
    + r"""
wp_cache_flush();
$parentController=new WC_REST_Products_Controller();
$childController=new WC_REST_Product_Variations_Controller();
$rows=[];
foreach (['both','pool','onlyQ','onlyS'] as $prefix) {
    $get=static fn($suffix)=>wc_get_product(wc_get_product_id_by_sku($prefix.'-'.$suffix));
    $p=$get('BED'); $q=$get('Q'); $s=$get('S');
    $read=static function($product,$controller,$route)use($p){
        $req=new WP_REST_Request('GET',$route);
        $req->set_param('id',$product->get_id());
        $req->set_param('product_id',$p->get_id());
        $req->set_param('context','view');
        $resp=$controller->prepare_object_for_response($product,$req);
        if($resp->get_status()!==200 || get_current_user_id()) exit(6);
        return rest_get_server()->response_to_data($resp,false);
    };
    $path='/wc/v3/products/'.$p->get_id();
    $row=[$read($p,$parentController,$path)+[
        'min_quantity'=>2,'max_quantity'=>4,'group_of_quantity'=>2,'combine_variations'=>'yes'
    ]];
    foreach ([$q,$s] as $v) {
        $row[]=$read($v,$childController,$path.'/variations/'.$v->get_id())
            + ['variation_quantity_rules'=>'no'];
    }
    $row[]=twinbell_read($q,$s);
    $rows[$prefix]=$row;
}
echo json_encode($rows,JSON_THROW_ON_ERROR);
"""
)


def launch(root, app, args):
    return subprocess.run(
        [sys.executable, "-I", "-B", "-S", app, *args],
        cwd=root,
        check=False,
        capture_output=True,
        timeout=10,
    )


def stage(root):
    for old, new in [
        (APP, "import_shop.py"),
        (ROOT / "tools/offerwatch_renew_lotbell.py", "lot.py"),
        (ROOT / "tools/offerwatch_renew_twinbell.py", "compare.py"),
    ]:
        shutil.copyfile(old, root / new)


def put(root, rows):
    for path, data in zip(FILES, rows, strict=True):
        (root / path).write_text(json.dumps(data), encoding="utf-8")


@unittest.skipUnless(
    os.getenv("LOTBELL_IMPORT_LIVE") == "1", "optional isolated WooCommerce fixture"
)
class LocalShop(unittest.TestCase):
    def test_full_v3_responses_four_stock_owners(self):
        from optional import catch_renew_clerk_live as lab

        with tempfile.TemporaryDirectory(dir=ROOT / "artifacts", prefix="i") as root:
            folder = Path(root) / "tmp"
            folder.mkdir()
            tmp = SimpleNamespace(
                TemporaryDirectory=lambda **kw: tempfile.TemporaryDirectory(
                    dir=folder, prefix=kw["prefix"]
                )
            )
            with (
                patch.object(lab.runtime, "tempfile", tmp),
                lab.store(Path(root)) as (_, call),
            ):

                def read(script):
                    p = call("eval", script)
                    self.assertEqual(p.returncode, 0)
                    self.assertFalse(p.stderr)
                    return p.stdout.strip()

                self.assertEqual(read(SEED), b"ready")
                observed = json.loads(read(CONTROLLERS))
            stage(folder)
            for mode, rows in observed.items():
                with self.subTest(mode=mode):
                    marks = [v["manage_stock"] for v in rows[:3]]
                    if os.getenv("LOTBELL_IMPORT_STATS") == "1":
                        print(
                            mode, marks, [len(r) for r in rows[:3]], rows[3]["relation"]
                        )
                    names = [mode + "-Q", mode + "-S"]
                    result = shop.convert(*rows, names, parent_only=True)
                    self.assertEqual(
                        marks,
                        {
                            "both": [False, True, True],
                            "pool": [True, "parent", "parent"],
                            "onlyQ": [True, True, "parent"],
                            "onlyS": [True, "parent", True],
                        }[mode],
                    )
                    menu = lot.publish(result, names)
                    self.assertEqual(
                        menu["allowed"],
                        {
                            "both": ["11"],
                            "pool": ["11"],
                            "onlyQ": ["11"],
                            "onlyS": ["11", "22"],
                        }[mode],
                    )
                    put(folder, rows)
                    for script in (APP, folder / "import_shop.py"):
                        proc = launch(folder, script, [*FILES, *names, ASSERTION])
                        self.assertEqual(proc.returncode, 0)
                        self.assertFalse(proc.stderr)
                        self.assertTrue(json.loads(proc.stdout) == result)


def fixture():
    product = {
        "id": 7,
        "type": "variable",
        "variations": [12, 11],
        "combine_variations": "yes",
        "min_quantity": 2,
        "max_quantity": "4",
        "group_of_quantity": 2,
        "status": "publish",
        "manage_stock": False,
        "sold_individually": False,
        "description": "unrelated-private-text",
        "meta_data": [{"key": "internal", "value": 0.2}],
    }
    fields = {
        "parent_id": 7,
        "status": "publish",
        "purchasable": True,
        "variation_quantity_rules": "no",
        "min_quantity": None,
        "max_quantity": "",
        "price": "96000.00",
        "regular_price": "120000",
        "sale_price": "96000",
        "on_sale": True,
        "manage_stock": True,
        "stock_quantity": 4,
        "stock_status": "instock",
        "backorders": "no",
        "backorders_allowed": False,
    }
    variations = [dict(fields, id=11 + i, sku=sku) for i, sku in enumerate(LABELS)]
    stock = {
        "relation": "separate",
        "items": [{"sku": sku, "unit": 96000, "left": 3} for sku in LABELS],
    }
    return [product, *variations, stock]


def project(rows):
    return shop.convert(*rows, LABELS, parent_only=True)


class Offline(unittest.TestCase):
    def test_full_responses_are_minimized_and_publishable(self):
        rows = fixture()
        local = project(rows)
        self.assertEqual(set(local["product"]), lot.PROFILE)
        self.assertEqual(set(local["variations"][0]), {"id", "parent_id", "sku"})
        self.assertEqual(lot.publish(local, LABELS)["allowed"], ["11", "22"])
        rows[0].update(manage_stock=True, stock_quantity=4)
        rows[2]["manage_stock"] = "parent"
        self.assertEqual(lot.publish(project(rows), LABELS)["allowed"], ["11", "22"])
        rows[1]["manage_stock"] = "parent"
        rows[3]["relation"] = "shared"
        self.assertEqual(lot.publish(project(rows), LABELS)["allowed"], ["11"])
        rows[0]["max_quantity"] = ""
        project(rows)
        with self.assertRaises(ValueError):
            shop.convert(*rows, LABELS)

    def test_inconsistent_records_and_overrides(self):
        for index, key, values in [
            (0, "max_quantity", [False, 2.0, None, "5", "04", " 4"]),
            (0, "min_quantity", ["2", 0, None, True]),
            (0, "group_of_quantity", [3, "2", False]),
            (0, "variations", [[11, 11], [12, 13], [11, 12, 13], [11, 12.0]]),
            (0, "type", ["simple", "variation"]),
            (0, "status", ["draft", "private"]),
            (0, "manage_stock", [True, 1]),
            (0, "sold_individually", [True, 0]),
            (0, "combine_variations", [True, "maybe", None]),
            (0, "price", ["95000", 0]),
            (0, "meta_data", [[{"key": "_min_max_rules", "value": "yes"}]]),
            (1, "variation_quantity_rules", [None, "yes", "", False, 0]),
            (1, "sku", ["OW-S", "ow-q"]),
            (1, "parent_id", [8, "7", 7.0]),
            (
                1,
                "price",
                [96000, 96000.0, "96000.01", "0096000", "9.6e4", "96001", "0", "-2"],
            ),
            (1, "sale_price", ["", "94000"]),
            (1, "on_sale", [False, 1]),
            (1, "date_on_sale_to_gmt", ["2000-01-01T00:00:00", "bad"]),
            (2, "date_on_sale_from_gmt", ["2999-01-01T00:00:00"]),
            (2, "currency", ["USD"]),
            (2, "currency_minor_unit", [2, False]),
            (2, "group_of_quantity", [0, 2, False]),
            (2, "min_quantity", ["1", 3]),
            (2, "max_quantity", [1]),
            (2, "combine_variations", ["no"]),
            (2, "variation_maximum_allowed_quantity", [1]),
            (2, "purchasable", [False, 1]),
            (2, "stock_quantity", [1, 2.2, "4"]),
            (2, "stock_status", ["outofstock"]),
            (2, "backorders", ["yes"]),
            (3, "relation", ["shared", "unknown", "private"]),
        ]:
            for value in values:
                with self.subTest(index=index, key=key):
                    rows = fixture()
                    rows[index][key] = value
                    with self.assertRaises((ValueError, TypeError)):
                        project(rows)
        for index, key in [
            (0, "min_quantity"),
            (1, "variation_quantity_rules"),
            (2, "price"),
        ]:
            rows = fixture()
            del rows[index][key]
            with self.assertRaises((KeyError, ValueError)):
                project(rows)
        for key, value in [("unit", 95000), ("left", True), ("leak", 0)]:
            rows = fixture()
            rows[-1]["items"][0][key] = value
            with self.assertRaises(ValueError):
                project(rows)

    def test_source_and_kit_cli_do_not_print_raw_input(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            stage(root)
            put(root, fixture())
            args = [*FILES, *LABELS, ASSERTION]
            good = []
            for script in [APP, root / "import_shop.py"]:
                p = launch(root, script, args)
                self.assertEqual(p.returncode, 0)
                self.assertFalse(p.stderr)
                self.assertEqual(json.loads(p.stdout), project(fixture()))
                self.assertNotIn(b"unrelated-private-text", p.stdout)
                good.append(p.stdout)
            self.assertEqual(*good)
            (root / "local.json").write_bytes(good[0])
            p = launch(root, root / "lot.py", ["publish", "local.json", *LABELS])
            self.assertEqual(json.loads(p.stdout)["allowed"], ["11", "22"])

            def refuses(target):
                p = launch(root, APP, target)
                self.assertNotEqual(p.returncode, 0)
                self.assertFalse(p.stdout)
                self.assertEqual(p.stderr.decode().strip(), shop.MESSAGE)

            refuses(args[:-1])
            refuses(["unrelated-private-file", *args[1:]])
            for damaged in [
                b'{"key":"unrelated-private-text","key":0}',
                b'{"x":NaN}',
                b"{",
                b"{}",
                b"\xff",
                b" " * (shop.MAX_BYTES + 1),
            ]:
                (root / FILES[0]).write_bytes(damaged)
                refuses(args)

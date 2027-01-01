"""Local lot-size profile, controller projection and final cart observations only."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tests.test_catch_renew_rulebell_woo import SEED
from tests.test_catch_renew_twinbell_woo import LOCAL, PHP, ROOT

POLICY = ROOT / "optional/catch_renew_lotbell_policy.php"
CASES = {
    "open": ("yes", 1, 4, 1),
    "cap3": ("yes", 1, 3, 1),
    "min3": ("yes", 3, 4, 1),
    "even": ("yes", 2, 4, 2),
    "triple": ("yes", 3, 3, 3),
    "four": ("yes", 4, 4, 4),
    "each2": ("no", 2, 2, 2),
    "each1": ("no", 1, 1, 1),
    "other": None,
}


def expected(ids, mode):
    if not CASES[mode]:
        return None
    combined, minimum, maximum, group = CASES[mode]
    return {
        "id": ids["OW-BED"],
        "type": "variable",
        "variations": sorted((ids["OW-Q"], ids["OW-S"])),
        "combine_variations": combined,
        "min_quantity": minimum,
        "max_quantity": maximum,
        "group_of_quantity": group,
    }


BASE = (
    LOCAL
    + rf"""
require_once {json.dumps(str(POLICY))};
$ids=[];
foreach (['OW-BED','OW-Q','OW-S'] as $sku) $ids[$sku]=wc_get_product_id_by_sku($sku);
"""
)
WRITE = (
    BASE
    + r"""
lotbell_write($ids,'triple');
echo json_encode($ids,JSON_THROW_ON_ERROR);
"""
)
READ = (
    BASE
    + r"""
lotbell_install();
$obs=[];
$observer=static function($response,$product,$request)use(&$obs,$ids){
    if(!($response instanceof WP_REST_Response) || $response->get_status()!==200
        || $request->get_route()!=='/wc/v3/products/'.$ids['OW-BED']
        || $product->get_id()!==$ids['OW-BED'] || get_current_user_id()) exit(5);
    $body=$response->get_data();
    $obs[]=isset($body['min_quantity']);
    // Additional fields on the internal response must never be exported.
    $body['unrelated_fixture_key']='discard';
    $response->set_data($body);
    return $response;
};
add_filter('woocommerce_rest_prepare_product_object',$observer,21,3);
$rows=[lotbell_product($ids)];
foreach (['open','cap3','min3','even','triple','four','each2','each1','other'] as $name){
    lotbell_write($ids,$name);
    $rows[]=lotbell_product($ids);
}
lotbell_write($ids,'even');
remove_filter('woocommerce_rest_prepare_product_object','lotbell_fields',12);
$missing=lotbell_product($ids);
echo json_encode([$rows,$obs,$missing,get_current_user_id()],JSON_THROW_ON_ERROR);
"""
)
CART = (
    BASE
    + r"""
lotbell_install();
if (!WC()->cart) wc_load_cart();
if (!WC()->cart->is_empty()||get_current_user_id()!==0) exit(5);
$controller=new Automattic\WooCommerce\StoreApi\Utilities\CartController();
$errors=static fn()=>$controller->get_cart_errors()->get_error_codes();
lotbell_write($ids,'triple');
$out=[$errors()];
$queen=$controller->add_to_cart(['id'=>$ids['OW-Q'],'quantity'=>1]);
$out[]=$errors();
$single=$controller->add_to_cart(['id'=>$ids['OW-S'],'quantity'=>2]);
$out[]=$errors();
foreach (['even','cap3','min3','each2','each1','other'] as $mode){
    lotbell_write($ids,$mode);
    $out[]=$errors();
}
$controller->set_cart_item_quantity($queen,2);
$out[]=$errors();
lotbell_write($ids,'each2');
$out[]=$errors();
$out[]=WC()->cart->get_cart_contents_count();
WC()->cart->empty_cart(false);
echo json_encode($out,JSON_THROW_ON_ERROR);
"""
)


@unittest.skipUnless(
    os.getenv("LOTBELL_WOO_LIVE") == "1", "optional local WooCommerce installation"
)
class LocalShop(unittest.TestCase):
    def test_real_product_controller_and_cart(self):
        from optional import catch_renew_clerk_live as lab

        with tempfile.TemporaryDirectory(dir=ROOT / "artifacts", prefix="l") as root:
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

                def invoke(script):
                    p = call("eval", script)
                    self.assertEqual(p.returncode, 0, p.stderr[-500:])
                    self.assertEqual(p.stderr, b"")
                    return p.stdout.strip()

                self.assertEqual(invoke(SEED), b"ready")
                ids = json.loads(invoke(WRITE))
                rows, flags, missing, uid = json.loads(invoke(READ))
                self.assertEqual(rows, [expected(ids, k) for k in ["triple", *CASES]])
                self.assertEqual(flags, [True] * 9 + [False, False])
                self.assertIsNone(missing)
                self.assertEqual(uid, 0)
                invalid = ["lotbell_quantity"]
                self.assertEqual(
                    json.loads(invoke(CART)),
                    [
                        [],
                        invalid,
                        [],
                        invalid,
                        [],
                        [],
                        invalid,
                        invalid,
                        [],
                        ["lotbell_foreign"],
                        [],
                        4,
                    ],
                )


# This harness exercises the actual final-cart callback with deterministic split lines.
# Only the opt-in test above uses the WooCommerce response formatter.
MOCK = r"""
require $argv[1];
const WP_HOME='http://offerwatch.invalid';
const WP_HTTP_BLOCK_EXTERNAL=true;
const DISABLE_WP_CRON=true;
function get_current_user_id(){return 0;}
function wp_using_ext_object_cache(){return false;}
function wp_get_environment_type(){global $environment;return $environment;}
function update_option($key,$value,$autoload){
    global $saved;
    if($key!==LOTBELL_OPTION || $autoload !== false) exit(2);
    $saved=$value;
}
function get_option($key){global $saved;return $key===LOTBELL_OPTION?$saved:null;}
function wp_cache_flush(){return true;}
function add_action($name,$fn,$prio,$args){global $callbacks;$callbacks[$name]=$fn;}
function add_filter($name,$fn,$prio,$args){global $callbacks;$callbacks[$name]=$fn;}
class Basket {
    public array $items=[];
    function get_cart(){return $this->items;}
    function put($pid,$vid,$n){
        if($n) $this->items[]=['product_id'=>$pid,'variation_id'=>$vid,'quantity'=>$n];
    }
}
class Errors {
    public array $codes=[];
    function add($code,$message){$this->codes[]=$code;}
}
$ids=['OW-BED'=>7,'OW-Q'=>12,'OW-S'=>11];
$environment='production';
$refused=false;
try {lotbell_write($ids,'open');} catch(RuntimeException $error){$refused=true;}
$environment='local';
lotbell_install();
$rows=[];
foreach (['open','cap3','min3','even','triple','four','each2','each1','other'] as $rule) {
    lotbell_write($ids,$rule);
    foreach(range(0,5) as $q) foreach(range(0,5) as $s) {
        $cart=new Basket();
        $cart->put(8,13,8);
        $cart->put(7,12,intdiv($q,2));
        $cart->put(7,11,$s);
        $cart->put(7,12,$q-intdiv($q,2));
        $errors=new Errors();
        $callbacks['woocommerce_store_api_cart_errors']($errors,$cart);
        $rows[$rule][]=[$q,$s,$errors->codes];
    }
}
$rejections=[];
foreach ([[$ids,'bogus'],[array_replace($ids,['OW-Q'=>11]),'open'],[[],'open']] as $entry){
    try {lotbell_write(...$entry);$rejections[]=false;}
    catch(Throwable $error){$rejections[]=true;}
}
echo json_encode([$refused,$rows,array_keys($callbacks),$rejections],JSON_THROW_ON_ERROR);
"""


def permitted(mode, q, s):
    if q + s == 0:
        return True
    match mode:
        case "open":
            return q + s <= 4
        case "cap3":
            return q + s <= 3
        case "min3":
            return q + s in (3, 4)
        case "even":
            return q + s in (2, 4)
        case "triple":
            return q + s == 3
        case "four":
            return q + s == 4
        case "each2":
            return q in (0, 2) and s in (0, 2)
        case "each1":
            return q <= 1 and s <= 1
        case "other":
            return q <= 1
        case _:
            raise AssertionError(mode)


class Offline(unittest.TestCase):
    def test_final_cart_callback_and_only_two_hooks(self):
        php = str(PHP) if PHP.is_file() else shutil.which("php")
        if not php:
            self.skipTest("PHP not installed")
        env = os.environ.copy()
        if PHP.is_file():
            env["LD_LIBRARY_PATH"] = str(PHP.parents[1] / "lib/x86_64-linux-gnu")
        result = subprocess.run(
            [php, "-n", "-r", MOCK, str(POLICY)],
            env=env,
            capture_output=True,
            timeout=8,
            check=True,
        )
        self.assertEqual(result.stderr, b"")
        blocked, rows, hooks, rejections = json.loads(result.stdout)
        self.assertTrue(blocked)
        self.assertEqual(rejections, [True] * 3)
        self.assertEqual(
            hooks,
            [
                "woocommerce_store_api_cart_errors",
                "woocommerce_rest_prepare_product_object",
            ],
        )
        self.assertEqual(set(rows), set(CASES))
        for mode, observations in rows.items():
            code = "lotbell_foreign" if mode == "other" else "lotbell_quantity"
            self.assertEqual(len(observations), 36)
            for q, s, errors in observations:
                self.assertEqual(errors, [] if permitted(mode, q, s) else [code])

    def test_projection_matches_four_requests_for_every_stock_pair(self):
        from tools import offerwatch_renew_lotbell as lot

        ids = {"OW-BED": 7, "OW-Q": 12, "OW-S": 11}
        skus = ["OW-Q", "OW-S"]
        variants = [{"id": ids[sku], "sku": sku, "parent_id": 7} for sku in skus]
        stocks = [(False, q, s) for q in range(5) for s in range(5)]
        stocks.extend((True, n, n) for n in range(5))
        for mode in CASES:
            product = expected(ids, mode)
            for shared, q, s in stocks:
                stock = {
                    "relation": "shared" if shared else "separate",
                    "items": [
                        {"sku": "OW-Q", "unit": 96000, "left": q},
                        {"sku": "OW-S", "unit": 97000, "left": s},
                    ],
                }
                menu = lot.publish(
                    {"product": product, "variations": variants, "stock": stock}, skus
                )
                self.assertEqual(set(menu), {"format", "skus", "units", "allowed"})
                for pair in ("11", "12", "21", "22"):
                    a, b = map(int, pair)
                    actual = lot.choose(menu, skus, a, b, 4000, 390000)
                    if mode == "other":
                        self.assertEqual(
                            actual, {"enough": None, "total": None, "verdict": "review"}
                        )
                        continue
                    enough = a + b <= q if shared else a <= q and b <= s
                    self.assertIs(actual["enough"], enough and permitted(mode, a, b))
                    self.assertEqual(actual["total"], 96000 * a + 97000 * b + 4000)

    def test_sufficient_inventory_does_not_imply_smaller_orders_are_valid(self):
        from tools import offerwatch_renew_twinbell_choices as old

        failures = []
        for mode in CASES:
            if mode == "other":
                continue
            allowed = [pair for pair in old.PAIRS if permitted(mode, *map(int, pair))]
            if allowed not in old.ALLOWED:
                failures.append(mode)
        self.assertEqual(failures, ["min3", "even", "triple", "four", "each2"])

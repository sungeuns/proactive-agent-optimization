"""RuleBell local policy and privacy-limited seller output, no live merchant."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tests.test_catch_renew_twinbell_woo import LOCAL, PHP, ROOT
from tools import offerwatch_renew_twinbell_choices as choices

APP = ROOT / "tools/offerwatch_renew_rulebell_woo.php"
RULE = ROOT / "tools/offerwatch_renew_rulebell_policy.php"
TWIN = ROOT / "tools/offerwatch_renew_twinbell_woo.php"
SKUS = ["OW-Q", "OW-S"]
CASES = {
    "two": ["11", "12", "21", "22"],
    "q1": ["11", "12"],
    "s1": ["11", "21"],
    "sum3": ["11", "12", "21"],
    "unknown": None,
}


def menu(allowed):
    return {
        "skus": SKUS,
        "units": [None, None] if allowed is None else [96000, 97000],
        "allowed": allowed,
    }


SEED = (
    LOCAL
    + r"""
foreach (['manage_stock'=>'yes','hold_stock_minutes'=>'30','currency'=>'KRW',
    'price_num_decimals'=>'0','calc_taxes'=>'no','coming_soon'=>'no',
    'notify_no_stock_amount'=>'0','notify_low_stock'=>'no','notify_no_stock'=>'no']
    as $k=>$v) update_option('woocommerce_'.$k,$v);
$parent = new WC_Product_Variable();
$parent->set_status('publish');
$parent->set_name('Temporary pair');
$parent->set_sku('OW-BED');
$parent->set_tax_status('none');
$attr = new WC_Product_Attribute();
$attr->set_name('size');
$attr->set_visible(true);
$attr->set_variation(true);
$attr->set_options(['queen','single']);
$parent->set_attributes([$attr]);
$pid=$parent->save();
foreach (['queen','single'] as $i=>$size) {
    $v = new WC_Product_Variation();
    $v->set_parent_id($pid);
    $v->set_attributes(['size'=>$size]);
    $v->set_sku($i?'OW-S':'OW-Q');
    $v->set_status('publish');
    $v->set_regular_price('120000');
    $v->set_sale_price($i?'97000':'96000');
    $v->set_price($i?'97000':'96000');
    $v->set_manage_stock(true);
    $v->set_stock_quantity(5+$i);
    $v->set_stock_status('instock');
    $v->set_tax_status('none');
    $ids[$i]=$v->save();
}
WC_Product_Variable::sync($pid);
echo 'ready';
"""
)
CHECK = (
    LOCAL
    + r"""
require_once %s;
$read=static fn()=>rulebell_lookup('OW-Q','OW-S');
$rows=[];
foreach (['two','q1','s1','sum3','unknown','two'] as $mode) {
    rulebell_policy($mode);
    $rows[]=$read();
}
$foreign=static fn($x)=>$x;
$bad=[];
foreach (['store_api_product_quantity_maximum','store_api_validate_add_to_cart',
    'store_api_cart_item_quantity_validation','store_api_cart_errors',
    'store_api_validate_cart_item','quantity_input_max','add_to_cart_validation',
    'check_cart_items','store_api_product_quantity_limit'] as $suffix) {
    $hook='woocommerce_'.$suffix;
    add_filter($hook,$foreign,0);
    $bad[]=$read();
    if (has_filter($hook,$foreign)!==0) exit(4);
    remove_filter($hook,$foreign,0);
}
$after=$read();
remove_filter('woocommerce_store_api_cart_errors',['RuleBellPolicy','finalCart'],12);
$missing=$read();
echo json_encode([$rows,$bad,$after,$missing],JSON_THROW_ON_ERROR);
"""
)


CART = (
    LOCAL
    + r"""
if (!WC()->cart) wc_load_cart();
if (get_current_user_id() || !WC()->cart->is_empty()) exit(5);
$controller=new Automattic\WooCommerce\StoreApi\Utilities\CartController();
$q=wc_get_product_id_by_sku('OW-Q');
$s=wc_get_product_id_by_sku('OW-S');
$reject = static function($call) {
    try {
        $call();
        return null;
    } catch (Automattic\WooCommerce\StoreApi\Exceptions\RouteException $error) {
        return [$error->getCode(),$error->getErrorCode()];
    }
};
rulebell_policy('sum3');
$controller->add_to_cart(['id'=>$q,'quantity'=>2]);
$key=$controller->add_to_cart(['id'=>$s,'quantity'=>1]);
$results=[];
$results[]=$reject(static fn()=>$controller->add_to_cart(['id'=>$s,'quantity'=>1]));
$results[]=$reject(static fn()=>$controller->set_cart_item_quantity($key,2));
$results[]=RuleBellPolicy::quantities(WC()->cart);
$errors=static fn()=>$controller->get_cart_errors()->get_error_codes();
$results[]=$errors();
rulebell_policy('two');
$controller->set_cart_item_quantity($key,2);
$results[]=RuleBellPolicy::quantities(WC()->cart);
$results[]=$errors();
foreach (['sum3','unknown','two'] as $mode) {
    rulebell_policy($mode);
    $results[]=$errors();
}
WC()->cart->empty_cart(false);
echo json_encode($results,JSON_THROW_ON_ERROR);
"""
)


@unittest.skipUnless(
    os.getenv("RULEBELL_WOO_LIVE") == "1", "optional isolated WC fixture"
)
class LocalShop(unittest.TestCase):
    def test_wp_cli_preloaded_and_missing_rule(self):
        from optional import catch_renew_clerk_live as lab

        with tempfile.TemporaryDirectory(dir=ROOT / "artifacts", prefix="r") as root:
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

                def invoke(*args):
                    p = call(*args)
                    self.assertEqual(p.returncode, 0, p.stderr[-500:])
                    self.assertEqual(p.stderr, b"")
                    return p.stdout.strip()

                self.assertEqual(invoke("eval", SEED), b"ready")
                bootstrap = Path(root) / "merchant.php"
                bootstrap.write_text(
                    "<?php\nWP_CLI::add_hook('after_wp_load',static function(){require_once "
                    + json.dumps(str(RULE))
                    + "; rulebell_policy('q1');});\n"
                )
                flag = "--require=" + str(bootstrap)
                args = ["eval-file", APP, "read", *SKUS]
                self.assertEqual(json.loads(invoke(*args)), menu(None))
                self.assertEqual(json.loads(invoke(flag, *args)), menu(CASES["q1"]))
                rows, bad, after, missing = json.loads(
                    invoke(flag, "eval", CHECK % json.dumps(str(APP)))
                )
                self.assertEqual(
                    rows, [menu(v) for v in CASES.values()] + [menu(CASES["two"])]
                )
                self.assertEqual(bad, [menu(None)] * 9)
                self.assertEqual(after, menu(CASES["two"]))
                self.assertEqual(missing, menu(None))
                cart = json.loads(invoke(flag, "eval", CART))
                reject = [400, "rulebell_quantity"]
                self.assertEqual(
                    cart,
                    [
                        reject,
                        reject,
                        [2, 1],
                        [],
                        [2, 2],
                        [],
                        ["rulebell_quantity"],
                        ["rulebell_foreign"],
                        [],
                    ],
                )


# Hook registry and stock summaries only. The optional test above covers real queries.
MOCK = r"""
const WP_HTTP_BLOCK_EXTERNAL = true;
require_once $argv[1];
require_once $argv[2];
function wp_get_environment_type(){global $env;return $env;}
function signature($fn){return is_array($fn)?implode('::',$fn):$fn;}
function add_filter($name,$fn,$priority=10,$args=1){
    global $wp_filter;
    $wp_filter[$name]??=(object)['callbacks'=>[]];
    $wp_filter[$name]->callbacks[$priority][signature($fn)]=[
        'function'=>$fn,'accepted_args'=>$args
    ];
}
function remove_filter($name,$fn,$priority=10){
    global $wp_filter;
    unset($wp_filter[$name]->callbacks[$priority][signature($fn)]);
    if(empty($wp_filter[$name]->callbacks[$priority])) unset($wp_filter[$name]->callbacks[$priority]);
}
function has_filter($name){global $wp_filter;return !empty($wp_filter[$name]->callbacks);}
class Item {
    function __construct(private $sku){}
    function get_sku($context){return $this->sku;}
}
$env='production';
$blocked=false;
try { rulebell_policy('two'); } catch (InvalidArgumentException $e) { $blocked=true; }
$env='local';
$trace=[rulebell_hooks()];
$prices=[96000,97000];
$rows=[];
foreach (['two','q1','s1','sum3','unknown','two'] as $mode){
    rulebell_policy($mode);
    $trace[]=rulebell_hooks();
    $limits=[];
    foreach (['OW-Q','OW-S','other'] as $sku){
        $v=new Item($sku);
        $limits[]=array_map(static fn($n)=>RuleBellPolicy::maximum($n,$v),range(0,8));
    }
    $menus=[];
    foreach (['separate','shared'] as $relation) {
        foreach(range(0,4) as $a) foreach(range(0,4) as $b) {
            if($relation==='shared' && $a!==$b) continue;
            $items=[
                ['sku'=>'OW-Q','unit'=>96000,'left'=>$a],
                ['sku'=>'OW-S','unit'=>97000,'left'=>$b]
            ];
            $menus[]=rulebell_hooks()?rulebell_menu(compact('relation','items')):
                        rulebell_unknown(['OW-Q','OW-S']);
        }
    }
    $rows[]=[$mode,$limits,$menus];
}
$rejected=[];
foreach(RuleBellPolicy::HOOKS as $name=>[$method,$arity]) {
    $callback=['RuleBellPolicy',$method];
    foreach([0,12,99] as $priority) {
        add_filter($name,'another',$priority,2);
        $rejected[]=!rulebell_hooks();
        remove_filter($name,'another',$priority);
    }
    add_filter($name,$callback,12,$arity+1);
    $rejected[]=!rulebell_hooks();
    remove_filter($name,$callback,12);
    $rejected[]=!rulebell_hooks();
    add_filter($name,$callback,11,$arity);
    $rejected[]=!rulebell_hooks();
    remove_filter($name,$callback,11);
    add_filter($name,$callback,12,$arity);
}
echo json_encode([$blocked,$trace,$rows,$rejected,rulebell_hooks()],JSON_THROW_ON_ERROR);
"""


class Offline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        php = str(PHP) if PHP.is_file() else shutil.which("php")
        if not php:
            raise unittest.SkipTest("PHP not installed")
        env = os.environ.copy()
        if PHP.is_file():
            env["LD_LIBRARY_PATH"] = str(PHP.parents[1] / "lib/x86_64-linux-gnu")

        def evaluate(policy, app):
            process = subprocess.run(
                [php, "-n", "-r", MOCK, str(policy), str(app)],
                capture_output=True,
                timeout=8,
                env=env,
                check=True,
            )
            if process.stderr:
                raise AssertionError(process.stderr)
            return json.loads(process.stdout)

        cls.result = evaluate(RULE, APP)
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            for src, name in [
                (RULE, RULE.name),
                (APP, APP.name),
                (TWIN, "twinbell.php"),
            ]:
                shutil.copyfile(src, folder / name)
            cls.kit = evaluate(folder / RULE.name, folder / APP.name)

    def test_callback_integrity(self):
        blocked, trace, _, rejected, restored = self.result
        self.assertTrue(blocked)
        self.assertEqual(trace, [False, True, True, True, True, False, True])
        self.assertEqual(rejected, [True] * 24)
        self.assertTrue(restored)
        self.assertEqual(self.result, self.kit)

    def test_maxima_use_only_the_selected_sku(self):
        for mode, limits, _ in self.result[2]:
            caps = [1 if mode == "q1" else 2, 1 if mode == "s1" else 2, 8]
            self.assertEqual(limits, [[min(n, cap) for n in range(9)] for cap in caps])

    def test_stock_menus_and_private_queries(self):
        stocks = [(False, a, b) for a in range(5) for b in range(5)]
        stocks.extend((True, n, n) for n in range(5))
        for mode, _, rows in self.result[2]:
            for (shared, a, b), row in zip(stocks, rows, strict=True):
                allowed = CASES[mode]
                if allowed is not None:
                    allowed = [
                        pair
                        for pair in allowed
                        if (
                            sum(map(int, pair)) <= a
                            if shared
                            else int(pair[0]) <= a and int(pair[1]) <= b
                        )
                    ]
                self.assertEqual(row, menu(allowed))
                for pair in choices.PAIRS:
                    q, s = map(int, pair)
                    out = choices.choose(row, SKUS, q, s, 4000, 390000)
                    if allowed is None:
                        self.assertEqual(
                            out, {"total": None, "enough": None, "verdict": "review"}
                        )
                    else:
                        self.assertEqual(out["total"], 96000 * q + 97000 * s + 4000)
                        self.assertIs(out["enough"], pair in allowed)
                        self.assertEqual(
                            out["verdict"], "possible" if pair in allowed else "short"
                        )

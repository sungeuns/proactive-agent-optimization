"""Offline PHP tests. Optional WP-CLI integration uses only a disposable local shop."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "tools/offerwatch_renew_shelfbell_woo.php"
PHP = ROOT / "artifacts/woo/runtime/usr/bin/php8.5"
SEED = r"""
if (PHP_SAPI !== 'cli' || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
    || wp_get_environment_type() !== 'local' || WP_HOME !== 'http://offerwatch.invalid'
    || DB_HOST !== 'localhost:'.getenv('OW_LAB').'/store.sock') exit(2);
foreach (['manage_stock'=>'yes','hold_stock_minutes'=>'30','currency'=>'KRW',
    'price_num_decimals'=>'0','calc_taxes'=>'no','coming_soon'=>'no',
    'notify_no_stock_amount'=>'0'] as $k=>$v) update_option('woocommerce_'.$k,$v);
foreach ([0,1,2,3] as $n) {
    $p = new WC_Product_Simple();
    $p->set_name('Temporary product '.$n);
    $p->set_sku('SB-'.$n);
    $p->set_status('publish');
    $p->set_regular_price('120000');
    $p->set_sale_price('96000');
    $p->set_price('96000');
    $p->set_manage_stock(true);
    $p->set_stock_quantity($n);
    $p->set_stock_status($n ? 'instock' : 'outofstock');
    $p->set_tax_status('none');
    if (!$p->save()) exit(3);
}
echo 'ready';
"""
CHECK = r"""
if (PHP_SAPI !== 'cli' || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
    || wp_get_environment_type() !== 'local' || WP_HOME !== 'http://offerwatch.invalid'
    || DB_HOST !== 'localhost:'.getenv('OW_LAB').'/store.sock') exit(2);
require_once %s;
$p=wc_get_product(wc_get_product_id_by_sku('SB-3'));
$writes=0;
add_filter('query',static function($sql)use(&$writes){
    if(!preg_match('/^\s*(SELECT|SHOW|DESCRIBE)\b/i',$sql)) ++$writes;
    return $sql;
});
$base=shelfbell_lookup('SB-3');
$filters=[];
foreach (['quantity_input_min','quantity_input_max','quantity_input_step','quantity_input_args',
          'store_api_product_quantity_limit','store_api_product_quantity_minimum',
          'store_api_product_quantity_maximum','store_api_product_quantity_multiple_of',
          'hold_stock_for_checkout'] as $name) {
    $hook='woocommerce_'.$name;
    $callback=static fn()=>false;
    add_filter($hook,$callback,0);
    $filters[]=shelfbell_read($p)['kind'];
    remove_filter($hook,$callback,0);
}
echo json_encode([$writes,$base,$filters],JSON_THROW_ON_ERROR);
"""


def expected(sku, n):
    return {
        "sku": sku,
        "unit": 96000 if n is not None else None,
        "left": n,
        "kind": "unknown" if n is None else ("none", "one", "pair")[n],
    }


@unittest.skipUnless(
    os.getenv("SHELFBELL_WOO_LIVE") == "1", "optional local WooCommerce lab"
)
class LocalShop(unittest.TestCase):
    def test_disposable_shop_no_orders(self):
        from optional import catch_renew_clerk_live as lab

        with tempfile.TemporaryDirectory(dir=ROOT / "artifacts", prefix="s") as root:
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
                for n in range(4):
                    sku = f"SB-{n}"
                    actual = json.loads(invoke("eval-file", APP, "read", sku))
                    self.assertEqual(actual, expected(sku, min(2, n)))
                writes, item, held = json.loads(
                    invoke("eval", CHECK % json.dumps(str(APP)))
                )
                self.assertEqual(item, expected("SB-3", 2))
                self.assertEqual(writes, 0)
                self.assertEqual(held, ["unknown"] * 9)


# Getter-only doubles. Any attempt to save or query unrelated product metadata fails.
MOCK = r"""
$wpdb=(object)['last_error'=>''];
$cfg=json_decode(stream_get_contents(STDIN),true,16,JSON_THROW_ON_ERROR);
require $argv[1];
function get_option($key,$fallback=null){
    global $cfg;
    return $cfg['options'][$key]??defaults($key,$fallback);
}
function defaults($key,$fallback){
    return ['woocommerce_currency'=>'KRW','woocommerce_manage_stock'=>'yes',
            'woocommerce_hold_stock_minutes'=>'30','woocommerce_schema_version'=>'1140'][$key]??$fallback;
}
function get_current_user_id(){global $cfg;return $cfg['user']??0;}
function get_woocommerce_currency(){global $cfg;return $cfg['currency']??'KRW';}
function wc_get_price_decimals(){global $cfg;return $cfg['decimals']??0;}
function wc_tax_enabled(){global $cfg;return $cfg['tax']??false;}
function wc_is_stock_amount_integer(){return true;}
function has_filter($k){global $cfg;return 'woocommerce_'.($cfg['hook']??'')===$k?0:false;}
function get_post_status($id){global $cfg;return $id===1?($cfg['parent']??'publish'):'publish';}
function get_post_field($k,$id,$mode){global $cfg;return $cfg['password']??'';}
function get_post_meta($id,$key,$single){global $cfg;return $cfg['raw']??($cfg['p']['get_stock_quantity']??3);}
function wc_get_held_stock_quantity($p){
    global $cfg,$wpdb;
    if (!empty($cfg['fail'])) throw new RuntimeException('test failure');
    $wpdb->last_error=$cfg['dbError']??'';
    return array_key_exists('held',$cfg)?$cfg['held']:0;
}
function wc_get_product_id_by_sku($sku){return $sku==='missing'?0:2;}
function wc_get_product($id){
    global $cfg;
    if($id===1) return new WC_Product_Variable();
    if($id!==2) throw new RuntimeException();
    if(($cfg['type']??'')==='parent') return new WC_Product_Variable();
    return ($cfg['type']??'')==='simple'?new WC_Product_Simple():new WC_Product_Variation();
}
class WC_Product {
    function __call($method,$params){
        global $cfg;
        if(isset($cfg['p'])&&array_key_exists($method,$cfg['p'])) return $cfg['p'][$method];
        $values=[
            'get_sku'=>'OW-Q','get_status'=>'publish','get_parent_id'=>1,
            'get_id'=>$this instanceof WC_Product_Variable?1:2,
            'get_catalog_visibility'=>'visible','get_changes'=>[],
            'get_attributes'=>['size'=>'queen'],'variation_is_active'=>true,
            'variation_is_visible'=>true,'is_purchasable'=>true,
            'is_sold_individually'=>false,'get_backorders'=>'no','backorders_allowed'=>false,
            'managing_stock'=>true,'get_manage_stock'=>true,'get_stock_managed_by_id'=>2,
            'get_stock_quantity'=>3,'get_min_purchase_quantity'=>1,'get_max_purchase_quantity'=>3,
            'get_purchase_quantity_step'=>1,'get_stock_status'=>'instock','is_in_stock'=>true,
            'get_price'=>$cfg['price']??'96000','get_sale_price'=>$cfg['price']??'96000',
            'is_on_sale'=>true,'get_regular_price'=>'120000'
        ];
        if(!array_key_exists($method,$values)) exit(3);
        return $values[$method];
    }
}
class WC_Product_Simple extends WC_Product {}
class WC_Product_Variation extends WC_Product {}
class WC_Product_Variable extends WC_Product {}
echo json_encode(shelfbell_lookup($cfg['key']??'OW-Q'),JSON_THROW_ON_ERROR);
"""


class LocalMock(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.php = str(PHP) if PHP.is_file() else shutil.which("php")
        if not cls.php:
            raise unittest.SkipTest("PHP not installed")

    def invoke(self, **params):
        env = os.environ.copy()
        if PHP.is_file():
            env["LD_LIBRARY_PATH"] = str(PHP.parents[1] / "lib/x86_64-linux-gnu")
        proc = subprocess.run(
            [self.php, "-n", "-r", MOCK, str(APP)],
            input=json.dumps(params).encode(),
            capture_output=True,
            timeout=8,
            check=True,
            env=env,
        )
        self.assertEqual(proc.stderr, b"")
        return json.loads(proc.stdout)

    def test_three_units_guest_with_partial_holds(self):
        for tag in ("variation", "simple"):
            for held, n in enumerate((2, 2, 1, 0)):
                with self.subTest(product_type=tag, held=held):
                    self.assertEqual(
                        self.invoke(type=tag, held=held), expected("OW-Q", n)
                    )

    def test_stock_exhaustion_and_zero_is_not_unknown(self):
        empty = {
            "get_stock_quantity": 0,
            "get_max_purchase_quantity": 0,
            "get_stock_status": "outofstock",
            "is_in_stock": False,
        }
        self.assertEqual(self.invoke(p=empty), expected("OW-Q", 0))
        for invalid in (-1, 4, 1.5, None, True, "2"):
            self.assertEqual(self.invoke(held=invalid), expected("OW-Q", None))
        for fields in (
            {"dbError": "SQL error"},
            {"fail": True},
            {"raw": "3.5"},
            {"raw": "4"},
        ):
            self.assertEqual(self.invoke(**fields), expected("OW-Q", None))

    def test_unsupported_product_and_sale_conditions(self):
        cases = {
            "get_sku": "wrong",
            "get_status": "draft",
            "is_purchasable": False,
            "variation_is_visible": False,
            "variation_is_active": False,
            "get_attributes": {"size": ""},
            "get_catalog_visibility": "hidden",
            "get_manage_stock": "parent",
            "managing_stock": False,
            "get_stock_managed_by_id": 1,
            "get_backorders": "notify",
            "backorders_allowed": True,
            "is_sold_individually": True,
            "get_changes": {"price": 1},
            "get_min_purchase_quantity": 2,
            "get_max_purchase_quantity": 1,
            "get_purchase_quantity_step": 2,
            "get_price": "95000",
            "get_stock_status": "onbackorder",
            "is_in_stock": False,
            "get_stock_quantity": 2.2,
        }
        for method, value in cases.items():
            with self.subTest(method=method):
                self.assertEqual(self.invoke(p={method: value}), expected("OW-Q", None))
        for fields in (
            {"currency": "USD"},
            {"decimals": 2},
            {"tax": True},
            {"user": 7},
            {"password": "protected"},
            {"parent": "draft"},
            {"type": "parent"},
            {"hook": "quantity_input_min"},
            {"options": {"woocommerce_schema_version": "420"}},
            {"options": {"woocommerce_hold_stock_minutes": 0}},
            {"options": {"woocommerce_manage_stock": "no"}},
        ):
            self.assertEqual(self.invoke(**fields), expected("OW-Q", None))

    def test_price_format_and_support_limit(self):
        self.assertEqual(self.invoke(price="96000.00"), expected("OW-Q", 2))
        self.assertEqual(self.invoke(price="30000000")["unit"], 30000000)
        for amount in ("30000001", "0", "5e2", "2.50", False, " 96000", "-1"):
            self.assertEqual(self.invoke(price=amount), expected("OW-Q", None))

    def test_invalid_or_different_identity(self):
        for value in ("", "OW-Q\n", "ㅡ", "x" * 65):
            self.assertEqual(self.invoke(key=value), expected(None, None))
        self.assertEqual(self.invoke(key="missing"), expected("missing", None))
        self.assertEqual(self.invoke(key="ow-q"), expected("ow-q", None))

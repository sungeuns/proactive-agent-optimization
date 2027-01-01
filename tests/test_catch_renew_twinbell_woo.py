"""TwinBell offline PHP doubles and a disposable, opt-in WooCommerce draft test."""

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
APP = ROOT / "tools/offerwatch_renew_twinbell_woo.php"
PHP = ROOT / "artifacts/woo/runtime/usr/bin/php8.5"

LOCAL = r"""
if (PHP_SAPI !== 'cli' || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
    || wp_get_environment_type() !== 'local' || WP_HOME !== 'http://offerwatch.invalid'
    || DB_HOST !== 'localhost:'.getenv('OW_LAB').'/store.sock') exit(2);
"""
SEED = (
    LOCAL
    + r"""
foreach (['manage_stock'=>'yes','hold_stock_minutes'=>'30','currency'=>'KRW',
    'price_num_decimals'=>'0','calc_taxes'=>'no','coming_soon'=>'no',
    'notify_no_stock_amount'=>'0','notify_low_stock'=>'no','notify_no_stock'=>'no']
    as $k=>$v) update_option('woocommerce_'.$k,$v);
foreach (['both'=>[true,true], 'pool'=>[false,false],
          'onlyQ'=>[true,false], 'onlyS'=>[false,true]] as $prefix=>$own) {
    $parent = new WC_Product_Variable();
    $parent->set_status('publish');
    $parent->set_name('Temporary '.$prefix);
    $parent->set_sku($prefix.'-BED');
    $parent->set_tax_status('none');
    $parent->set_manage_stock($prefix!=='both');
    $parent->set_stock_quantity($prefix==='both'?null:5);
    $parent->set_stock_status('instock');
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
        $v->set_sku($prefix.($i?'-S':'-Q'));
        $v->set_status('publish');
        $v->set_regular_price('120000');
        $v->set_sale_price($i?'97000':'96000');
        $v->set_price($i?'97000':'96000');
        $v->set_manage_stock($own[$i]);
        $v->set_stock_quantity($own[$i]?($i?9:2):null);
        $v->set_stock_status('instock');
        $v->set_tax_status('none');
        $ids[$i]=$v->save();
    }
    WC_Product_Variable::sync($pid);
    foreach ($ids as $i=>$id) {
        $o=new WC_Order();
        $o->set_status('checkout-draft');
        $o->set_created_via('twinbell-lab');
        $o->set_currency('KRW');
        $o->save();
        if (!$o->add_product(wc_get_product($id),$i?2:1)) exit(3);
        $o->save();
        wc_reserve_stock_for_order($o,30);
    }
}
echo 'ready';
"""
)
CHECK = (
    LOCAL
    + r"""
require_once %s;
$q=wc_get_product(wc_get_product_id_by_sku('pool-Q'));
$s=wc_get_product(wc_get_product_id_by_sku('pool-S'));
$writes=0;
add_filter('query',static function($sql)use(&$writes){
    if(!preg_match('/^\s*(SELECT|SHOW|DESCRIBE)\b/i',$sql)) ++$writes;
    return $sql;
});
$base=twinbell_read($s,$q);
$originalWrites=$writes;
global $wpdb;
$attempt=static function($ok)use($wpdb){
    $wpdb->query('SET @twinbell_probe = 1');
    return $ok;
};
add_filter('woocommerce_variation_is_purchasable',$attempt);
$denied=twinbell_read($q,$s);
remove_filter('woocommerce_variation_is_purchasable',$attempt);
$probe=$wpdb->get_var('SELECT @twinbell_probe');
// Update only the isolated test shop after the read. Both product objects are stale.
$wpdb->update($wpdb->postmeta,['meta_value'=>'9'],
              ['post_id'=>$q->get_parent_id(),'meta_key'=>'_stock']);
$stale=twinbell_read($q,$s);
echo json_encode([$base,$originalWrites,$stale,$denied,$probe],JSON_THROW_ON_ERROR);
"""
)


def expected(prefix, counts=None, *, reverse=False):
    relation = (
        "unknown" if counts is None else ("shared" if prefix == "pool" else "separate")
    )
    items = [
        {
            "sku": prefix + suffix,
            "unit": None if counts is None else 96000 + 1000 * i,
            "left": None if counts is None else counts[i],
        }
        for i, suffix in enumerate(("-Q", "-S"))
    ]
    return {"relation": relation, "items": items[::-1] if reverse else items}


@unittest.skipUnless(
    os.getenv("TWINBELL_WOO_LIVE") == "1", "optional local WooCommerce lab"
)
class LocalShop(unittest.TestCase):
    def test_disposable_store_draft_holds(self):
        from optional import catch_renew_clerk_live as lab

        with tempfile.TemporaryDirectory(dir=ROOT / "artifacts", prefix="t") as root:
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
                for prefix, counts in (
                    ("pool", (2, 2)),
                    ("both", (1, 4)),
                    ("onlyQ", (1, 3)),
                    ("onlyS", (4, 4)),
                ):
                    with self.subTest(mode=prefix):
                        actual = json.loads(
                            invoke(
                                "eval-file", APP, "read", prefix + "-Q", prefix + "-S"
                            )
                        )
                        self.assertEqual(actual, expected(prefix, counts))
                base, writes, stale, denied, probe = json.loads(
                    invoke("eval", CHECK % json.dumps(str(APP)))
                )
                self.assertEqual(base, expected("pool", (2, 2), reverse=True))
                self.assertEqual(writes, 0)
                self.assertEqual(stale, expected("pool"))
                self.assertEqual(denied, expected("pool"))
                self.assertIsNone(probe)


# Standard-product doubles, uncached metadata and a separate stream of holds.
MOCK = r"""
require $argv[1];
const ARRAY_A='ARRAY_A';
$cfg=json_decode(stream_get_contents(STDIN),true,64,JSON_THROW_ON_ERROR);
$mode=$cfg['mode']??'pool';
$calls=[];
$pass=0;
$filter=null;
$stocks=$cfg['stocks']??[5,2,9];
$owners=match($mode){
    'pool'=>[1,1,1], 'both'=>[1,2,3], 'onlyQ'=>[1,2,1], 'onlyS'=>[1,1,3]
};
function get_option($k,$fallback=null){
    return ['woocommerce_currency'=>'KRW','woocommerce_manage_stock'=>'yes',
            'woocommerce_hold_stock_minutes'=>'30','woocommerce_schema_version'=>'1140'][$k]??$fallback;
}
function get_current_user_id(){global $cfg; return $cfg['user']??0;}
function get_woocommerce_currency(){global $cfg; return $cfg['currency']??'KRW';}
function wc_get_price_decimals(){return 0;}
function wc_tax_enabled(){return false;}
function wc_is_stock_amount_integer(){return true;}
function has_filter($key){global $cfg;return $key==='woocommerce_'.($cfg['hook']??'')?0:false;}
function add_filter($key,$fn,$n){global $filter; if($filter || $key!=='query') exit(2); $filter=$fn;}
function remove_filter($key,$fn,$n){global $filter;if($filter!==$fn)exit(3); $filter=null;}
function get_post_status($id){return 'publish';}
function get_post_field($key,$id,$mode){return '';}
function wc_get_product_id_by_sku($sku){
    global $mode;
    return match ($sku){$mode.'-Q'=>2, $mode.'-S'=>3, default=>0};
}
function wc_get_product($id){
    return $id===1 ? new WC_Product_Variable(1) : new WC_Product_Variation($id);
}
function wc_get_held_stock_quantity($v){
    global $cfg,$calls,$wpdb,$pass;
    $calls[]=$v->id;
    $wpdb->last_error=$cfg['error']??'';
    if(!empty($cfg['throws'])) throw new RuntimeException('failed');
    $holds=$cfg['held']??[3,1,2];
    if($pass===2) $holds=$cfg['later']??$holds;
    return $holds[$v->id-1];
}
function sku($id){global $mode; return $mode.($id===2?'-Q':'-S');}
function sizeName($id){global $cfg;return $id===2?'queen':($cfg['size']??'single');}
function unit($id){global $cfg;return $id===2?($cfg['unit']??'96000'):'97000';}
class Attr {
    function get_variation(){return true;}
}
class Product {
    function __construct(public int $id){}
    function __call($method,$args){
        global $cfg,$stocks,$owners;
        $id=$this->id;
        $owner=$owners[$id-1];
        $stock=$stocks[$owner-1];
        $owns=$id===$owner;
        if(isset($cfg['override'][$id][$method])) return $cfg['override'][$id][$method];
        return match ($method) {
            'get_id'=>$id,'get_parent_id'=>1,'get_status'=>'publish','get_sku'=>sku($id),
            'get_catalog_visibility'=>'visible','get_changes'=>[],
            'get_attributes'=>['size'=>$id===1?new Attr():sizeName($id)],
            'is_on_sale','is_purchasable','variation_is_visible','variation_is_active'=>true,
            'get_regular_price'=>'120000','get_price','get_sale_price'=>unit($id),
            'get_date_on_sale_from','get_date_on_sale_to'=>null,
            'get_stock_status'=>$stock?'instock':'outofstock','is_in_stock'=>$stock>0,
            'get_backorders'=>'no','backorders_allowed','is_sold_individually'=>false,
            'get_min_purchase_quantity','get_purchase_quantity_step'=>1,
            'get_stock_quantity','get_max_purchase_quantity'=>$stock,
            'managing_stock','get_manage_stock'=>$owns?true:(($args[0]??'')==='edit'?false:'parent'),
            'get_stock_managed_by_id'=>$owner,default=>exit(4)
        };
    }
}
class WC_Product_Variable extends Product {}
class WC_Product_Variation extends Product {}
class Database {
    public $posts='posts',$postmeta='postmeta',$last_error='';
    function prepare($sql,...$ids){return vsprintf($sql,$ids);}
    function get_results($sql,$kind){
        global $cfg,$filter,$pass,$stocks,$owners;
        if($filter($sql)!==$sql || $kind!==ARRAY_A) exit(5);
        if(isset($cfg['write']) && $filter('UPDATE posts SET x=1')!=='') exit(6);
        $pass++;
        $rows=[];
        foreach([1,2,3] as $id){
            $pool=$owners[$id-1];
            $stock=$stocks[$pool-1];
            $data=['_stock_status'=>$stock?'instock':'outofstock',
                   '_manage_stock'=>$pool===$id?'yes':'no','_backorders'=>'no',
                   '_stock'=>$pool===$id?(string)$stock:''];
            if($id!==1) $data+=['_sku'=>sku($id),'attribute_size'=>sizeName($id),
                               '_price'=>unit($id),'_sale_price'=>unit($id),'_regular_price'=>'120000'];
            if($id===2) $data=($cfg['meta']??[])+$data;
            if($pass===2 && $id===3) $data=($cfg['change']??[])+$data;
            foreach($data as $key=>$value) {
                $rows[]=['ID'=>$id,'post_parent'=>$id===1?0:1,
                         'post_type'=>$id===1?'product':'product_variation',
                         'post_status'=>'publish','open_post'=>1,'meta_key'=>$key,'meta_value'=>$value];
            }
        }
        if(isset($cfg['duplicate'])) $rows[]=$rows[0];
        return $rows;
    }
}
$wpdb=new Database();
$keys=$cfg['keys']??[sku(2),sku(3)];
$row=twinbell_lookup(...$keys);
if($filter!==null) exit(7);
echo json_encode([$row,$calls,$pass],JSON_THROW_ON_ERROR);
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

    def test_owner_is_read_once_per_sample_and_order_preserved(self):
        for mode, counts, ids in (
            ("pool", (2, 2), [1]),
            ("both", (1, 4), [2, 3]),
            ("onlyQ", (1, 2), [2, 1]),
            ("onlyS", (2, 4), [1, 3]),
        ):
            for reverse in (False, True):
                keys = [mode + "-Q", mode + "-S"]
                if reverse:
                    keys.reverse()
                row, calls, passes = self.invoke(mode=mode, keys=keys)
                self.assertEqual(row, expected(mode, counts, reverse=reverse))
                self.assertEqual(calls, (ids[::-1] if reverse else ids) * 2)
                self.assertEqual(passes, 2)

    def test_ceiling_and_full_holds(self):
        for stock in range(9):
            for held in {0, stock, stock // 2}:
                row, _, _ = self.invoke(stocks=[stock, 2, 9], held=[held, 0, 0])
                left = min(4, stock - held)
                self.assertEqual(row, expected("pool", (left, left)))
        for invalid in (-1, 6, 2.5, "2", False, None):
            self.assertEqual(self.invoke(held=[invalid, 0, 0])[0], expected("pool"))

    def test_change_even_above_ceiling_or_in_inactive_price(self):
        for args in (
            {"stocks": [8, 2, 9], "held": [1, 0, 0], "later": [2, 0, 0]},
            {"change": {"_regular_price": "121000"}},
            {"change": {"_manage_stock": "yes"}},
            {"change": {"_sale_price_dates_to": "100"}},
            {"change": {"attribute_size": "other"}},
        ):
            row, _, passes = self.invoke(**args)
            self.assertEqual(row, expected("pool"))
            self.assertEqual(passes, 2)

    def test_invalid_identity_or_query_and_inconsistent_pair(self):
        for args in (
            {"error": "DB error"},
            {"write": True},
            {"duplicate": True},
            {"throws": True},
            {"size": ""},
            {"size": "queen"},
            {"user": 2},
            {"currency": "USD"},
            {"hook": "query_for_reserved_stock"},
            {"hook": "quantity_input_step"},
            {"meta": {"_sku": "other"}},
            {"meta": {"_price": "95000"}},
            {"meta": {"_sale_price_dates_from": "1800000000"}},
            {"unit": "30000001"},
            {"unit": "0"},
            {"unit": "999.01"},
            {"unit": False},
        ):
            with self.subTest(args=args):
                self.assertEqual(self.invoke(**args)[0], expected("pool"))
        self.assertEqual(self.invoke(unit="30000000")[0]["items"][0]["unit"], 30000000)
        for keys in (["pool-Q", "pool-Q"], ["pool-q", "pool-S"], ["bad\n", "pool-S"]):
            row, calls, _ = self.invoke(keys=keys)
            self.assertEqual(row["relation"], "unknown")
            self.assertEqual(calls, [])
            for item in row["items"]:
                self.assertIsNone(item["unit"])
                self.assertIsNone(item["left"])

    def test_invalid_owner_or_option(self):
        for target, overrides in [
            (
                1,
                {
                    "get_manage_stock": False,
                    "get_stock_managed_by_id": 2,
                    "backorders_allowed": True,
                    "get_stock_quantity": 5.5,
                    "get_catalog_visibility": "hidden",
                },
            ),
            (
                3,
                {
                    "get_parent_id": 2,
                    "get_stock_managed_by_id": 3,
                    "get_sku": "pool-Q",
                    "get_changes": {"price": 1},
                    "is_sold_individually": True,
                    "is_purchasable": False,
                    "get_min_purchase_quantity": 2,
                    "get_max_purchase_quantity": 1,
                    "get_purchase_quantity_step": 2,
                    "variation_is_active": False,
                    "variation_is_visible": False,
                    "get_stock_quantity": 4,
                    "get_backorders": "notify",
                    "get_stock_status": "outofstock",
                },
            ),
        ]:
            for method, value in overrides.items():
                with self.subTest(method=method):
                    self.assertEqual(
                        self.invoke(override={target: {method: value}})[0],
                        expected("pool"),
                    )

"""Offline PHP checks for public postcode binding and shipping evidence."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from optional.woo import runtime
from tools.lantern_tag_local import receipt

SCRIPT = runtime.ROOT / "tools/lantern_route_cart.php"
# Model two regions with identical fees but different method instances. Require
# the actual CLI entry point and capture only its final, redacted output.
STUB = r"""
namespace OfferWatch\Tag {
    function won($v){return is_string($v) && ctype_digit($v);}
    function custom_rates(){return false;}
    function tap_scope($id){return [10,'LOC01','ShopTrial',time() + 60];}
}
namespace {
define('WP_CLI',true);
define('ABSPATH',__DIR__);
define('WP_HTTP_BLOCK_EXTERNAL',true);
define('DISABLE_WP_CRON',true);
$case=json_decode(stream_get_contents(STDIN),true,32,JSON_THROW_ON_ERROR);
define('OFFERWATCH_TAG',['route'=>$case['route']]);
$args=$case['args'];
$adds=0;
function get_current_user_id(){return 0;}
function wp_get_environment_type(){return 'local';}
function wp_get_mu_plugins(){return [];}
function wp_using_ext_object_cache(){return false;}
function is_multisite(){return false;}
function get_woocommerce_currency(){return 'KRW';}
function wc_get_price_decimals(){return 0;}
function wc_shipping_enabled(){return true;}
function add_filter(...$args){}
function get_num_queries(){return 41;}
function did_action($hook){return $GLOBALS['adds'];}
function wp_json_encode($body){return json_encode($body,JSON_THROW_ON_ERROR);}
function get_option($key){
    return match ($key) {
        'active_plugins'=>array_merge(['woocommerce/woocommerce.php','offerwatch-tag/offerwatch-tag.php'],
                                     $GLOBALS['case']['extra']),
        'flat'=>['tax_status'=>'none','cost'=>'4000'],
        default=>false
    };
}
function get_post($id){
    return (object)['post_type'=>'product','post_status'=>'publish','post_password'=>''];
}
class WC_Product_Simple {
    function __call($key,$args){
        return match($key) {
            'get_id'=>10, 'get_sku'=>'LOC01', 'get_catalog_visibility'=>'visible',
            'get_price','get_regular_price'=>'95000', 'get_tax_status'=>'none',
            'is_on_sale','is_on_backorder','get_shipping_class_id'=>false,
            'is_type','is_visible','is_purchasable','is_in_stock','needs_shipping','has_enough_stock'=>true
        };
    }
}
function wc_get_product($id){return new WC_Product_Simple();}
class Synthetic {
    function has_session(){return false;}
    function is_empty(){return true;}
    function get_id(){return 0;}
    function get_shipping_countries(){return ['KR'=>'KR'];}
    function get_allowed_countries(){return ['KR'=>'KR'];}
    function destroy_session(){$GLOBALS['discarded']=true;}
}
function WC(){
    $env=new Synthetic();
    return (object)['session'=>$env,'cart'=>$env,'customer'=>$env,'countries'=>$env];
}
class WC_Shipping_Flat_Rate {
    public $id='flat_rate', $enabled='yes';
    function __construct(public int $num){}
    function get_instance_id(){return $this->num;}
    function get_rate_id(){return 'flat_rate:'.$this->num;}
    function get_instance_option_key(){return 'flat';}
}
class WC_Shipping_Zones {
    function __construct(public int $id){}
    static function get_zone_matching_package($package){
        return new self($package['destination']['postcode']==='63122'?2:1);
    }
    function get_id(){return $this->id;}
    function get_shipping_methods($enabled){
        $instance=2*$this->id;
        return [$instance=>new WC_Shipping_Flat_Rate($instance)];
    }
}
class WP_REST_Request {
    function __construct($method,public string $path){}
    function set_body($body){
        $v=json_decode($body,true);
        if (isset($v['shipping_address']) && $v['shipping_address']['postcode']!==$GLOBALS['args'][2]) exit(3);
    }
    function set_header(...$args){}
    function get_status(){return str_ends_with($this->path,'/add-item')?201:200;}
    function get_headers(){return ['Nonce'=>'fixture'];}
    function get_data(){
        $b=$GLOBALS['case']['cart'];
        if ($this->get_status()===201) {
            $GLOBALS['adds']++;
        } else {
            $b['items_count']=0;
            $b['items']=[];
        }
        return $b;
    }
}
function rest_do_request($request){return $request;}
require $argv[1];
if (empty($discarded)) exit(3);
}
"""


class RouteGuest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, cls.php = runtime.binaries()
        if not shutil.which(str(cls.php[0])):
            raise unittest.SkipTest("PHP CLI unavailable")
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.env = runtime.cli_env(Path(folder.name), base)

    def run_case(
        self, sample, instance, change=None, *, fail=False, extra=(), route=True
    ):
        currency = {"currency_code": "KRW", "currency_minor_unit": 0}
        addr = {"country": "KR", "state": "", "postcode": sample}
        line = dict(
            currency,
            line_total="95000",
            line_subtotal="95000",
            line_total_tax="0",
            line_subtotal_tax="0",
        )
        item = {
            "id": 10,
            "sku": "LOC01",
            "key": "hidden",
            "quantity": 1,
            "totals": line,
            "show_backorder_badge": False,
            "item_data": [],
            "variation": [],
        }
        rate = dict(
            currency,
            selected=True,
            instance_id=instance,
            method_id="flat_rate",
            rate_id=f"flat_rate:{instance}",
            price="4000",
            taxes="0",
        )
        package = {
            "package_id": 0,
            "destination": addr.copy(),
            "shipping_rates": [rate],
            "items": [{"key": "hidden", "quantity": 1}],
        }
        totals = dict(
            currency,
            total_items="95000",
            total_shipping="4000",
            total_price="99000",
            total_items_tax="0",
            total_fees="0",
            total_fees_tax="0",
            total_discount="0",
            total_discount_tax="0",
            total_shipping_tax="0",
            total_tax="0",
            tax_lines=[],
        )
        body = {
            "items": [item],
            "items_count": 1,
            "totals": totals,
            "shipping_address": addr,
            "billing_address": addr,
            "errors": [],
            "fees": [],
            "coupons": [],
            "shipping_rates": [package],
            "has_calculated_shipping": True,
            "needs_shipping": True,
        }
        if change:
            change(body, package, rate)
        case = {
            "args": ["10", "LOC01", sample],
            "cart": body,
            "extra": extra,
            "route": route,
        }
        r = subprocess.run(
            [*self.php, "-r", STUB, SCRIPT],
            input=json.dumps(case).encode(),
            capture_output=True,
            env=self.env,
            timeout=6,
            check=False,
        )
        if fail:
            self.assertEqual((r.returncode, r.stdout), (2, b""))
            self.assertEqual(r.stderr, b"Hold. No verified guest quote.\n")
            return None
        self.assertEqual((r.returncode, r.stderr), (0, b""))
        self.assertNotIn(b"hidden", r.stdout)
        row = json.loads(r.stdout)
        self.assertEqual(
            (row["sample"], row["adds"], row["series"]), (sample, 1, "ShopTrial")
        )
        self.assertEqual(receipt(row["cart"])["total"], 99000)
        return row["zone"]

    def test_same_amount_different_zone(self):
        self.assertEqual(self.run_case("00000", 2), 1)
        self.assertEqual(self.run_case("63122", 4), 2)
        self.run_case("63122", 2, fail=True)
        self.run_case("00000", 4, fail=True)

    def test_no_private_inputs_or_extra_plugins(self):
        for sample in ("0000", "123456", "０0000", "12345\n", 63122):
            self.run_case(sample, 2, fail=True)
        self.run_case("00000", 2, fail=True, extra=["crm/example.php"])
        for route in (False, 1, "true", None):
            self.run_case("00000", 2, fail=True, route=route)

    def test_wrong_destination_or_extra_cost(self):
        for mutation in [
            lambda b, p, r: p["destination"].update(postcode="00001"),
            lambda b, p, r: p["destination"].update(city="extra"),
            lambda b, p, r: p["items"][0].update(key="different"),
            lambda b, p, r: r.update(rate_id="flat_rate:4"),
            lambda b, p, r: r.update(selected=False),
            lambda b, p, r: b["totals"].update(total_fees="1"),
            lambda b, p, r: b["errors"].append({}),
            lambda b, p, r: b["coupons"].append({}),
        ]:
            self.run_case("00000", 2, mutation, fail=True)

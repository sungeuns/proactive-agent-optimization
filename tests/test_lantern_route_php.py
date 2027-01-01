"""Exercise the seller's zone projection without loading a shop."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from optional.woo import runtime

SOURCE = runtime.ROOT / "tools/lantern_route.php"
STUB = r"""
namespace OfferWatch\Tag {
    function won($v) {return is_string($v) && preg_match('/^(0|[1-9][0-9]{0,11})$/D',$v);}
}
namespace {
define('WP_CLI',true);
define('ABSPATH',__DIR__);
require $argv[1];
$in=json_decode(stream_get_contents(STDIN),true,16,JSON_THROW_ON_ERROR);
function get_option($k) {return $GLOBALS['in'][$k];}
class WC_Shipping_Zone {
    function get_id(){return 2;}
    function get_zone_order(){return 0;}
    function get_zone_locations(){
        global $in;
        $out=[(object)['type'=>'country','code'=>$in['country']]];
        foreach ($in['patterns'] as $code) $out[]=(object)['type'=>'postcode','code'=>$code];
        return $out;
    }
    function get_shipping_methods($enabled){
        global $in;
        if (!$enabled) throw new Exception('Expected only enabled rates.');
        return array_map(static fn($name)=>new $name(),$in['methods']);
    }
}
class WC_Shipping_Flat_Rate {
    public $enabled='yes';
    function get_instance_option_key(){return 'flat';}
    function get_instance_id(){return 33;}
}
class WC_Shipping_Free_Shipping extends WC_Shipping_Flat_Rate {
    function get_instance_option_key(){return 'free';}
    function get_instance_id(){return 34;}
}
try {
    echo json_encode(ow_route_zone(new WC_Shipping_Zone(),$in['unit']),JSON_THROW_ON_ERROR);
} catch (RuntimeException $e) {echo 'null';}
}
"""

FLAT = "WC_Shipping_Flat_Rate"
FREE = "WC_Shipping_Free_Shipping"


class RoutePHP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, cls.php = runtime.binaries()
        if not shutil.which(str(cls.php[0])):
            raise unittest.SkipTest("Local PHP CLI unavailable")
        work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        cls.env = runtime.cli_env(Path(work.name), base)

    def project(self, **change):
        data = {
            "country": "KR",
            "unit": 95000,
            "patterns": [],
            "methods": [FLAT, FREE],
            "flat": {"cost": "0", "type": "order", "tax_status": "none"},
            "free": {"requires": "min_amount", "min_amount": "95001"},
        } | change
        return json.loads(
            subprocess.check_output(
                [*self.php, "-d", "allow_url_fopen=0", "-r", STUB, SOURCE],
                input=json.dumps(data).encode(),
                env=self.env,
                timeout=8,
            )
        )

    def test_all_patterns_preserved(self):
        patterns = ["63122", "63*", "63000...63999", "04524", "0*", "0000*"]
        self.assertEqual(
            self.project(patterns=patterns),
            {
                "id": 2,
                "order": 0,
                "patterns": sorted(patterns),
                "method": "flat_rate:33",
                "fee": 0,
            },
        )

    def test_free_and_zero_flat_are_distinct(self):
        self.assertEqual(self.project()["method"], "flat_rate:33")
        self.assertEqual(self.project(unit=95001)["method"], "free_shipping:34")
        self.assertIsNone(self.project(methods=[FREE]))
        self.assertIsNone(self.project(methods=[]))

    def test_reject_uncertain_rates(self):
        for changes in (
            {"country": "JP"},
            {"methods": [FLAT, FLAT]},
            {"methods": [FREE, FREE]},
            {"flat": {"cost": "5000.1", "tax_status": "none"}},
            {"flat": {"cost": "5000", "tax_status": "taxable"}},
            {"flat": {"cost": "5000", "tax_status": "none", "class_cost_1": "10"}},
            {"free": {"requires": "coupon"}},
        ):
            with self.subTest(changes=changes):
                self.assertIsNone(self.project(**changes))

    def test_unknown_pattern_cannot_become_fallback(self):
        for pattern in (
            "*",
            "63000*",
            "63**",
            "63122\n",
            "63000..63122",
            "63999...63000",
            12345,
        ):
            with self.subTest(pattern=pattern):
                self.assertIsNone(self.project(patterns=[pattern]))
        self.assertIsNone(self.project(patterns=["63122", "63122"]))
        items = [f"{n:05d}" for n in range(33)]
        self.assertIsNone(self.project(patterns=items))
        self.assertEqual(self.project(patterns=items[:-1])["patterns"], items[:-1])

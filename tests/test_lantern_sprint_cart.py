"""Exercise a complete local guest batch and failures after the first receipt."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from optional.woo import runtime
from tests.test_lantern_route_cart import SCRIPT, STUB
from tools.lantern_tag_local import receipt

SPRINT = SCRIPT.with_name("lantern_sprint_cart.php")
# Use Route's two equal-priced zones and real receipt checks. Only the REST
# fixture changes, to retain a cart between consecutive address updates.
SHOP = (
    STUB.split("class WP_REST_Request {")[0]
    .replace(
        "return 41;",
        "return 41 + $GLOBALS['calls'] + (int)!empty($GLOBALS['discarded']);",
    )
    .replace("time() + 60", "$GLOBALS['expiry']")
)
REST = r"""
$expiry = time() + 60;
$calls = 0;
$fault = $case['fault'];
function has_filter($key){return $GLOBALS['fault']==='cache';}
class WP_REST_Request {
    public array $headers = [];
    public array $payload = [];
    function __construct(public string $method, public string $path){}
    function set_body($body){$this->payload=json_decode($body,true);}
    function set_header($k,$v){$this->headers[$k]=$v;}
    function get_status(){return str_ends_with($this->path,'/add-item')?201:200;}
    function get_headers(){
        global $fault, $calls;
        return $fault==='nonce' && $calls===3 ? [] : ['Nonce'=>'private-'.$calls];
    }
    function get_data(){
        global $args, $calls, $adds, $fault, $expiry;
        $code=$args[max(0,$calls-3)];
        $address=['country'=>'KR','postcode'=>$code,'state'=>''];
        $body=['items'=>[],'items_count'=>0,'billing_address'=>$address,'shipping_address'=>$address,
               'errors'=>[],'coupons'=>[],'fees'=>[]];
        if ($calls<3) return $body;
        if ($calls===3) ++$adds;
        $bad=$calls===4 ? $fault : '';
        if ($bad==='add') ++$adds;
        if ($bad==='scope') ++$expiry;
        if ($bad==='billing') $body['billing_address']['postcode']=$args[0];
        if ($bad==='shipping') $body['shipping_address']['postcode']=$args[0];
        if ($bad==='package') $address['postcode']=$args[0];
        if ($bad==='fees') $body['fees'][]=['total'=>'1'];
        $instance=($code==='63122' && $bad!=='rate')?4:2;
        $currency=['currency_code'=>'KRW','currency_minor_unit'=>0];
        $key=$bad==='key'?'private-changed':'private-key';
        $line=['quantity'=>1,'key'=>$key];
        $body['items_count']=1;
        $body['items'][]=$line+['id'=>10,'sku'=>'LOC01','show_backorder_badge'=>false,
            'item_data'=>[],'variation'=>[],'totals'=>$currency+['line_subtotal'=>'95000',
            'line_total'=>'95000','line_total_tax'=>'0','line_subtotal_tax'=>'0']];
        $body['needs_shipping']=$body['has_calculated_shipping']=true;
        $body['shipping_rates'][]=['package_id'=>0,'destination'=>$address,'items'=>[$line],
            'shipping_rates'=>[$currency+['selected'=>true,'price'=>'4000','taxes'=>'0',
            'instance_id'=>$instance,'method_id'=>'flat_rate','rate_id'=>'flat_rate:'.$instance]]];
        $body['totals']=$currency+['tax_lines'=>[],'total_items'=>'95000','total_price'=>'99000',
            'total_shipping'=>'4000','total_items_tax'=>'0','total_fees'=>'0','total_fees_tax'=>'0',
            'total_discount'=>'0','total_discount_tax'=>'0','total_shipping_tax'=>'0','total_tax'=>'0'];
        return $body;
    }
}
function rest_do_request($r){
    global $args,$calls;
    $suffix=match ($calls) {0=>'', 2=>'/add-item', default=>'/update-customer'};
    if ($r->path!=='/wc/store/v1/cart'.$suffix || $r->method!==($calls?'POST':'GET')) exit(3);
    if ($calls && $r->headers['Nonce']!=='private-'.$calls) exit(4);
    if ($calls===2 && $r->payload!==['id'=>10,'quantity'=>1]) exit(5);
    if ($suffix==='/update-customer') {
        $v=$r->payload;
        if ($v['shipping_address']!==$v['billing_address']
            || $v['shipping_address']['postcode']!==$args[max(0,$calls-2)]) exit(6);
    }
    ++$calls;
    return $r;
}
require $argv[1];
try {
    $rows=ow_sprint_carts($args);
} catch (RuntimeException $e) {
    $rows=null;
}
echo json_encode([$rows,$calls,!empty($discarded)],JSON_THROW_ON_ERROR);
}
"""


class SprintCart(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, cls.php = runtime.binaries()
        if not shutil.which(str(cls.php[0])):
            raise unittest.SkipTest("PHP CLI unavailable")
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.env = runtime.cli_env(Path(folder.name), base)
        source = SCRIPT.read_text()
        helpers = source[
            source.index("function ow_route_cart_check") : source.index(
                "function ow_route_cart_run"
            )
        ]
        cls.script = SHOP + helpers + REST

    def execute(self, samples, fault=""):
        case = {"args": samples, "fault": fault, "route": True, "extra": []}
        result = subprocess.run(
            [*self.php, "-r", self.script, SPRINT],
            input=json.dumps(case).encode(),
            env=self.env,
            timeout=6,
            capture_output=True,
            check=False,
        )
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        self.assertNotIn(b"private-", result.stdout)
        return json.loads(result.stdout)

    def test_one_add_multiple_destinations(self):
        for samples in (
            ["00000"],
            ["00000", "63122", "04524"],
            ["63122", "00000"],
            [f"{i:05d}" for i in range(12)],
        ):
            rows, calls, discarded = self.execute(samples)
            self.assertTrue(discarded)
            self.assertEqual(calls, len(samples) + 2)
            self.assertEqual(sum(r["queries"] for r in rows), 41 + calls + 1)
            end = 0
            for i, (row, code) in enumerate(zip(rows, samples, strict=True)):
                self.assertEqual(row["sample"], code)
                self.assertEqual(row["zone"], 2 if code == "63122" else 1)
                self.assertEqual(receipt(row["cart"])["total"], 99000)
                self.assertEqual(row["adds"], 0 if i else 1)
                self.assertEqual(len(row["sizes"]), 1 if i else 3)
                self.assertTrue(end <= row["at"] <= row["end"])
                end = row["end"]

    def test_reject_before_touching_cart(self):
        for samples in (
            [],
            ["00000"] * 2,
            ["00000", "０0000"],
            ["00000", 63122],
            ["00000", "63122\n"],
            [f"{i:05d}" for i in range(13)],
        ):
            self.assertEqual(self.execute(samples), [None, 0, False])
        self.assertEqual(self.execute(["00000"], "cache"), [None, 0, False])

    def test_discard_whole_batch_on_error(self):
        for fault in (
            "rate",
            "shipping",
            "billing",
            "package",
            "key",
            "add",
            "fees",
            "scope",
            "nonce",
        ):
            with self.subTest(fault=fault):
                outcome = self.execute(["00000", "63122", "04524"], fault)
                self.assertEqual(outcome, [None, 3 if fault == "nonce" else 4, True])

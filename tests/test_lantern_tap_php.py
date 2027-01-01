"""Exercise the packaged publisher logic with in-memory WordPress hooks and options."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from optional.woo import runtime

PLUGIN = runtime.ROOT / "woocommerce/offerwatch-tag"
# Each scenario gets a fresh PHP process. Replaying a recorded shutdown callback
# models a second request touching the same product with a fresh random token.
STUB = r"""
define('ABSPATH', __DIR__);
$approved = json_decode($argv[1],true,16,JSON_THROW_ON_ERROR);
$approved['until'] = time()+3600;
define('OFFERWATCH_TAG',$approved);
$hooks=[]; $options=[]; $emitted=[]; $reads=0; $login=0;
$unit=95000; $fee=5000; $available=true; $start=0; $end=0; $failed='';
function allowed() { return true; }
function add_action($hook,$cb,$priority=10) { $GLOBALS['hooks'][$hook][]=$cb; }
function do_action($hook,...$args) {
    foreach($GLOBALS['hooks'][$hook]??[] as $cb) $cb(...$args);
}
function get_current_user_id() { return $GLOBALS['login']; }
function get_option($key,$fallback=null) { return $GLOBALS['options'][$key]??$fallback; }
function update_option($key,$value,$autoload) {
    if($autoload!==false || $key===$GLOBALS['failed'] || get_option($key)===$value) return false;
    $GLOBALS['options'][$key]=$value;
    do_action('updated_option',$key);
    return true;
}
function add_option($key,$value,$unused,$autoload) {
    return get_option($key)===null && update_option($key,$value,$autoload);
}
class WC_Product {
    function __construct(public int $id) {}
    function get_id() { return $this->id; }
    function get_date_on_sale_from($context) {
        return $GLOBALS['start'] ? new DateTimeImmutable('@'.$GLOBALS['start']) : null;
    }
    function get_date_on_sale_to($context) {
        return $GLOBALS['end'] ? new DateTimeImmutable('@'.$GLOBALS['end']) : null;
    }
}
function wc_get_product($id) { return new WC_Product($id); }
function estimate($product) {
    global $reads,$unit,$fee,$available;
    ++$reads;
    if(!$available) return [];
    return ['id'=>$product->id,'sku'=>'LOC01','unit'=>$unit,'shipping'=>$fee,'total'=>$unit+$fee];
}
require 'peak.php';
require 'tap.php';
function read_tap($id=10) { return OfferWatch\Tag\tap_read($id); }
add_action('offerwatch_tap_dirty',static function($id) {
    if(!get_option('offerwatch_local_tap_dirty_'.$id)) exit(1);
    $GLOBALS['emitted'][]=$id;
});
$state='offerwatch_local_tap_10';
$dirty='offerwatch_local_tap_dirty_10';
$history='offerwatch_local_history_10';
"""


class TapPhpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base, _, cls.php = runtime.binaries()
        if not shutil.which(str(cls.php[0])):
            raise unittest.SkipTest("Local PHP CLI unavailable")
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.env = runtime.cli_env(Path(tmp.name), base)

    def scenario(self, code, **rules):
        approved = {
            "tap": True,
            "items": {"10": "LOC01"},
            "series": "ShopTrial",
            "history": "peaks",
        } | rules
        raw = subprocess.check_output(
            [
                *self.php,
                "-d",
                "allow_url_fopen=0",
                "-d",
                "sendmail_path=/bin/false",
                "-r",
                STUB + code + "\necho json_encode($result,JSON_THROW_ON_ERROR);",
                json.dumps(approved),
            ],
            env=self.env,
            cwd=PLUGIN,
            timeout=10,
            stdin=subprocess.DEVNULL,
        )
        return json.loads(raw)

    def test_shutdown_deduplicates_and_reads_final_fee(self):
        first, idle, before, signal, changed, same, returned, peaks = self.scenario("""
        $a=read_tap(); $count=$reads; $b=read_tap();
        $unit=90000;
        do_action('woocommerce_update_product',10);
        do_action('woocommerce_product_set_stock',wc_get_product(10));
        do_action('updated_option','woocommerce_flat_rate_3_settings');
        $prior=[count($hooks['shutdown']),get_option($dirty),$reads-$count];
        $unit=95000; $fee=5001;
        do_action('shutdown');
        $observed=[$emitted,$reads-$count];
        $c=read_tap();
        do_action('shutdown'); $d=read_tap();
        $fee=5000; do_action('shutdown'); $e=read_tap();
        $result=[$a,$b,$prior,$observed,$c,$d,$e,get_option($history)['peaks']];
        """)
        self.assertEqual(
            set(first),
            {"status", "id", "sku", "series", "rev", "unit", "fee", "until", "due"},
        )
        self.assertEqual(first["status"], "first")
        self.assertEqual(idle, first | {"status": "idle"})
        self.assertEqual(before, [1, None, 0])
        self.assertEqual(signal, [[10], 0])
        self.assertEqual(changed, first | {"status": "change", "rev": 2, "fee": 5001})
        self.assertEqual(same, changed | {"status": "same"})
        self.assertEqual(returned, first | {"status": "change", "rev": 3})
        self.assertEqual(peaks, [[[2, 100001]], 0])

    def test_eligibility_and_login(self):
        for settings in [
            {"tap": 1},
            {"tap": False},
            {"history": "two"},
            {"items": {"10": "LOC01", "11": "LOC02"}},
        ]:
            with self.subTest(settings=settings):
                self.assertEqual(
                    self.scenario(
                        """
                do_action('woocommerce_update_product',10); do_action('shutdown');
                $result=[read_tap(),$emitted,$reads];
                """,
                        **settings,
                    ),
                    [{"status": "hold"}, [], 0],
                )
        self.assertEqual(
            self.scenario("""
        $a=read_tap(11); $login=1; $b=read_tap();
        $login=0; $_COOKIE['x']=1; $c=read_tap();
        $result=[$a,$b,$c,$reads];
        """),
            [{"status": "hold"}] * 3 + [0],
        )

    def test_specific_callbacks_and_unrelated_edits(self):
        for hook, arg in [
            ("woocommerce_update_product", 10),
            ("woocommerce_product_set_stock_status", 10),
            ("updated_option", "woocommerce_free_shipping_5_settings"),
            ("updated_option", "woocommerce_flat_rate_19_settings"),
            ("added_option", "woocommerce_free_shipping_1_settings"),
            ("deleted_option", "woocommerce_flat_rate_9_settings"),
        ]:
            with self.subTest(hook=hook, arg=arg):
                self.assertEqual(
                    self.scenario(f"""
                read_tap();
                do_action('woocommerce_update_product',11);
                do_action('updated_option','woocommerce_flat_rate_1_settings_extra');
                $prior=isset($hooks['shutdown']);
                do_action('{hook}',{json.dumps(arg)});
                do_action('shutdown');
                $result=[$prior,$emitted,read_tap()['status']];
                """),
                    [False, [10], "same"],
                )

    def test_two_missed_writes_and_out_of_stock(self):
        for change in [
            "do_action('shutdown');",
            "$available=false;",
            "unset($options[$history]);",
            "unset($options[$state]);",
            "$options[$history]['rev']++;",
            "$options[$dirty]=['invalid'];",
        ]:
            with self.subTest(change=change):
                self.assertEqual(
                    self.scenario(
                        """
                read_tap(); do_action('woocommerce_update_product',10); do_action('shutdown');
                """
                        + change
                        + """
                $result=read_tap();
                """
                    ),
                    {"status": "hold"},
                )

    def test_failed_storage_and_other_publisher(self):
        self.assertEqual(
            self.scenario("""
        $failed=$dirty;
        do_action('woocommerce_update_product',10); do_action('shutdown');
        $failed=$state;
        $a=read_tap(); $failed=''; $b=read_tap();
        $result=[$emitted,$a,$b];
        """),
            [[], {"status": "hold"}, {"status": "hold"}],
        )
        self.assertEqual(
            self.scenario("""
        read_tap();
        OfferWatch\\Tag\\publish_history(10,1);
        $result=read_tap();
        """),
            {"status": "hold"},
        )

    def test_timer_only_rechecks_and_expires(self):
        self.assertEqual(
            self.scenario("""
        $start=time()+120; $end=time()+300;
        $a=read_tap();
        $options[$state]['due']=time()-1;
        $start=time()-1; $unit=90000;
        $b=read_tap();
        $options[$state]['due']=time()-1;
        $unit=95000; $expected=$end+1; $end=time()-1;
        $c=read_tap();
        $result=[$a['due']>time(),$b['due']===$expected,$c['due'],$c['rev'],$emitted];
        """),
            [True, True, 0, 3, []],
        )

    def test_real_fatal_at_shutdown_invalidates_signal(self):
        code = (
            STUB
            + r"""
        read_tap();
        do_action('woocommerce_update_product',10);
        $unit=90000;
        register_shutdown_function(static function() use ($dirty,$history) {
            do_action('shutdown');
            echo json_encode([get_option($dirty),$GLOBALS['emitted'],read_tap(),get_option($history)['rev']]);
        });
        trigger_error('Interrupted edit', E_USER_ERROR);
        """
        )
        approved = {
            "tap": True,
            "items": {"10": "LOC01"},
            "series": "ShopTrial",
            "history": "peaks",
        }
        run = subprocess.run(
            [
                *self.php,
                "-d",
                "allow_url_fopen=0",
                "-d",
                "sendmail_path=/bin/false",
                "-d",
                "display_errors=stderr",
                "-r",
                code,
                json.dumps(approved),
            ],
            env=self.env,
            cwd=PLUGIN,
            timeout=10,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
        )
        self.assertNotEqual(run.returncode, 0)
        self.assertIn(b"Interrupted edit", run.stderr)
        self.assertEqual(
            json.loads(run.stdout), [["failed"], [], {"status": "hold"}, 1]
        )

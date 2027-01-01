"""Exercise the actual PHP observer with tiny in-memory hook doubles. No site required."""

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from optional.wire_probe import PLUGIN, report, runtime

PHP = r"""
$case=json_decode(stream_get_contents(STDIN),true,16,JSON_THROW_ON_ERROR);
define('ABSPATH','fixture');
if (isset($case['env'])) define('WP_ENVIRONMENT_TYPE',$case['env']);
if (isset($case['target'])) define('OFFERWATCH_WIRE_PRODUCT',$case['target']);
define('WP_CLI',$case['cli']??false);
$hooks=[]; $reports=[]; $reads=0;
function wp_get_environment_type() { global $case; return $case['effective']??WP_ENVIRONMENT_TYPE; }
function is_multisite() { global $case; return $case['multi']??false; }
function add_action($name,$fn,$priority=10,$count=1) {
    global $hooks;
    if (!in_array($name,['woocommerce_update_product','shutdown'],true)) exit(2);
    $hooks[$name]=$fn;
}
function do_action($name,$aggregate) {
    global $reports;
    if ($name!=='offerwatch_wire_probe') exit(3);
    $reports[]=$aggregate;
}
function get_post_meta($target,$field,$single) {
    global $rows,$reads;
    if ($target!==17 || $field!=='_price' || $single) exit(4);
    ++$reads;
    if ($rows==='error') throw new RuntimeException('test');
    return $rows;
}
function doing_action($name) {
    global $edge;
    return $name==='wc_product_'.$edge.'_scheduled_sale';
}
class WC_Product_Simple {
    function __construct(private $item,private $value) {}
    function get_id() { return $this->item; }
    function is_type($type) { return $type==='simple'; }
    function get_price($context) {
        if ($context!=='edit') exit(5);
        return $this->value;
    }
}
require $argv[1];
foreach ($case['events'] as [$id,$item,$value,$rows,$edge]) {
    $object=$item===null ? new stdClass() : new WC_Product_Simple($item,$value);
    if (isset($hooks['woocommerce_update_product'])) $hooks['woocommerce_update_product']($id,$object);
}
if ($reports) exit(6);
$rows=$case['after'];
if (isset($hooks['shutdown'])) $hooks['shutdown']();
echo json_encode([$reports,$reads]);
"""

BASE, _, CMD = runtime.binaries()


@unittest.skipUnless(shutil.which(CMD[0]), "PHP CLI not present")
class Observer(unittest.TestCase):
    def observe(self, events=None, after=None, **kw):
        args = {
            "env": "staging",
            "target": 17,
            "events": events
            if events is not None
            else [[17, 17, "91.20", ["91.2"], ""]],
            "after": ["91.20"] if after is None else after,
        } | kw
        output = subprocess.run(
            [*CMD, "-r", PHP, "--", str(PLUGIN)],
            env=runtime.cli_env(Path("/tmp"), BASE),
            input=json.dumps(args).encode(),
            capture_output=True,
            check=True,
            timeout=5,
        )
        reports, reads = json.loads(output.stdout)
        if kw.get("cli") and reports:
            self.assertEqual(output.stderr.count(b"\n"), 1)
            self.assertEqual(json.loads(output.stderr), reports[0])
        else:
            self.assertEqual(output.stderr, b"")
        return reports, reads

    def test_explicit_environment_and_integer_required(self):
        for kw in (
            {"env": None},
            {"env": "production"},
            {"env": "development"},
            {"effective": "production"},
            {"multi": True},
            {"target": None},
            {"target": "17"},
            {"target": True},
            {"target": 0},
            {"target": [17]},
        ):
            with self.subTest(settings=kw):
                self.assertEqual(self.observe(**kw), ([], 0))

    def test_idle_and_unrelated_never_read(self):
        self.assertEqual(self.observe([], cli=True), ([], 0))
        self.assertEqual(
            self.observe(
                [
                    [18, 18, "1", ["1"], ""],
                    [17, 18, "1", ["1"], ""],
                    [17, None, "1", ["1"], ""],
                ],
                cli=True,
            ),
            ([], 0),
        )

    def test_normal_save_and_one_report_per_request(self):
        self.assertEqual(self.observe(), ([report()], 2))
        self.assertEqual(
            self.observe(
                [[17, 17, "90", ["100"], "start"], [17, 17, "100", ["90"], "end"]],
                after=["100.00"],
                cli=True,
                env="local",
            ),
            ([report(updates=2, starts=1, ends=1, differed=2)], 3),
        )

    def test_price_changed_again_or_unknown(self):
        self.assertEqual(self.observe(after=["93"]), ([report(final="mismatch")], 2))
        for values in ([], ["90", "91"], ["-90"], "error"):
            self.assertEqual(
                self.observe([[17, 17, "91", values, ""]], after=values),
                ([report(unknown=1, final="unknown")], 2),
            )
        self.assertEqual(
            self.observe([[17, 17, "", [""], ""]]),
            ([report(unknown=1, final="unknown")], 2),
        )

"""Check local guards and the native plugin/carts. Never contact a site."""

import json
import shutil
import subprocess
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_nowfeed_hook as observer

LOCAL = observer.plug.ROOT / "artifacts/woo/runtime/usr"
PHP = LOCAL / "bin/php8.5" if (LOCAL / "bin/php8.5").is_file() else shutil.which("php")
GUARDS = r"""
define('ABSPATH',__DIR__.'/');
$hooks=[]; $published=[];
function wp_get_environment_type(){return $GLOBALS['argv'][2];}
function current_user_can($key){return $key==='manage_woocommerce' && $GLOBALS['argv'][4]==='yes';}
function add_action($hook,$callback,$priority=10,$argc=1) {
    if($argc!==0)throw new RuntimeException('arguments requested');
    $GLOBALS['hooks'][$hook][]=[$callback,$priority];
}
function do_action(...$args){$GLOBALS['published'][]=$args;}
require $argv[1];
// Loading order must not prevent checks when WDR_VERSION appears later.
if ($argv[3] !== '-') define('WDR_VERSION',$argv[3]);
$_POST=['method'=>$argv[5]];
foreach (explode(',',$argv[6]) as $name) {
    foreach ($hooks[$name]??[] as [$callback,$priority]) {
        if ($name==='shutdown' && $priority!==-100)exit(2);
        if ($name==='wp_ajax_wdr_ajax' && $priority!==1)exit(3);
        $callback();
        if ($name!=='shutdown' && $published)exit(4);
    }
}
echo json_encode($published);
"""


class NowFeedObserverTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(
            observer.plug, "shop", side_effect=AssertionError("no live lab")
        ):
            cls.data = observer.frozen()
        cls.steps = {s["name"]: s for s in cls.data["steps"]}

    def test_wordpress_lifecycle_and_inactive_differential(self):
        install = self.steps["install"]["op"]
        disable = self.steps["uninstall"]["op"]
        self.assertFalse(install["active"])
        self.assertTrue(install["value"]["enabled"])
        self.assertTrue(disable["active"])
        self.assertFalse(disable["value"]["enabled"])
        self.assertEqual(install["value"]["digest"], disable["value"]["digest"])
        self.assertEqual(self.steps["control_save"]["cart"]["value"]["total"], 265960)
        self.assertEqual(self.steps["control_off"]["cart"]["value"]["total"], 289000)
        for name in ["install", "uninstall", "control_save", "control_off"]:
            self.assertEqual(self.steps[name]["op"]["calls"], 0)

    def test_shutdown_only_and_no_argument_even_for_multiple_inputs(self):
        hits = []
        for name, step in self.steps.items():
            op = step["op"]
            cart = step["cart"]
            self.assertEqual(cart["calls"], 0)
            self.assertGreater(cart["marks"][0][1], op["marks"][-1][1])
            if op["calls"]:
                hits.append(name)
                self.assertEqual(op["calls"], 1)
                self.assertEqual(op["arity"], [0])
                self.assertEqual(
                    [k for k, t in op["marks"][-3:]], ["-101", "refresh", "-99"]
                )
        self.assertEqual(len(hits), 11)
        self.assertEqual(
            [k for k, t in self.steps["admin"]["op"]["marks"]],
            ["start", "saved", "old", "-101", "refresh", "-99"],
        )
        for name in ["off", "on", "bulk_off", "bulk_on", "invalid"]:
            self.assertNotIn("old", dict(self.steps[name]["op"]["marks"]))

    def test_independent_guest_cart_totals(self):
        carts = [self.data["initial"], *(step["cart"] for step in self.data["steps"])]
        self.assertEqual(
            [guest["value"]["total"] for guest in carts],
            [
                289000,
                289000,
                269800,
                260200,
                275560,
                275560,
                275560,
                289000,
                289000,
                275560,
                289000,
                275560,
                289000,
                289000,
                265960,
                289000,
            ],
        )
        for guest in carts:
            v = guest["value"]
            a, b = v["lines"]
            self.assertEqual((a[0], b), (2, [1, 97000, 97000]))
            self.assertEqual(v["total"], a[1] * 2 + 97000)
        r = observer.report(self.data)
        self.assertEqual(len(r["changed"]), 8)
        self.assertEqual(r["same"], ["same", "invalid", "off_again"])

    def test_bad_or_duplicate_signals_and_inconsistent_carts(self):
        for field, value in [
            ("calls", 2),
            ("arity", [1]),
            ("marks", []),
            ("active", False),
        ]:
            sample = deepcopy(self.data)
            sample["steps"][1]["op"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                observer.report(sample)
        sample = deepcopy(self.data)
        sample["steps"][1]["cart"]["value"]["total"] += 1
        with self.assertRaises(ValueError):
            observer.report(sample)

    @unittest.skipUnless(PHP, "optional local PHP interpreter unavailable")
    def test_environment_version_role_and_deduplication(self):
        def invoke(
            env="local",
            version="2.6.18",
            permission="yes",
            method="manage_status",
            events="wp_ajax_wdr_ajax",
        ):
            settings = {"PATH": "/usr/bin:/bin"}
            if isinstance(PHP, Path):
                settings["LD_LIBRARY_PATH"] = str(LOCAL / "lib/x86_64-linux-gnu")
            result = subprocess.run(
                [
                    PHP,
                    "-n",
                    "-r",
                    GUARDS,
                    observer.PLUGIN,
                    env,
                    version,
                    permission,
                    method,
                    events + ",shutdown,shutdown",
                ],
                check=True,
                capture_output=True,
                timeout=4,
                env=settings,
            )
            return json.loads(result.stdout)

        for options in [
            {"env": "production"},
            {"env": "staging"},
            {"version": "2.6.17"},
            {"version": "-"},
            {"permission": "no"},
            {"method": "load_rules"},
            {"events": "wp_ajax_nopriv_wdr_ajax"},
        ]:
            with self.subTest(options=options):
                self.assertEqual(invoke(**options), [])
        expected = [["offerwatch_nowfeed_refresh"]]
        self.assertEqual(invoke(), expected)
        self.assertEqual(invoke(events="offerwatch_quotepulse_dirty"), expected)
        self.assertEqual(
            invoke(events="woocommerce_update_product_variation"), expected
        )
        self.assertEqual(
            invoke(
                events="wp_ajax_wdr_ajax,offerwatch_quotepulse_dirty,woocommerce_update_product"
            ),
            expected,
        )

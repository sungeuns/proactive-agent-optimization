"""Run with LANTERN_GUEST_LIVE=1 for a private WooCommerce and WP-CLI test."""

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from optional.woo import runtime
from tools import lantern_tag_local

SCRIPT = runtime.ROOT / "tools/lantern_guest.php"


class GuestPhp(unittest.TestCase):
    def test_reject_direct_php(self):
        base, _, php = runtime.binaries()
        if not shutil.which(str(php[0])):
            self.skipTest("PHP CLI unavailable")
        with tempfile.TemporaryDirectory() as temp:
            result = subprocess.run(
                [*php, SCRIPT, "10", "ShopTrial", "1", str(int(time.time()) + 10)],
                cwd=temp,
                env=runtime.cli_env(Path(temp), base),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=10,
                check=False,
            )
        self.assertEqual(
            (result.returncode, result.stdout, result.stderr), (2, b"", b"")
        )


if os.environ.get("LANTERN_GUEST_LIVE") == "1":
    from optional import lantern_tap_shop as shop

    class GuestStore(unittest.TestCase):
        def setUp(self):
            self.site = self.enterContext(shop.isolated())
            self.wp = [*self.site.php, shop.wp.PHAR, "--skip-packages", "--no-color"]

        def run_wp(self, *args):
            return subprocess.run(
                [*self.wp, *args],
                cwd=self.site.site,
                env=self.site.env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=16,
                check=False,
            )

        def sessions(self):
            code = (
                'global $wpdb; echo $wpdb->get_var("SELECT COUNT(*) '
                'FROM {$wpdb->prefix}woocommerce_sessions");'
            )
            r = self.run_wp("eval", code)
            self.assertEqual((r.returncode, r.stderr), (0, b""))
            return int(r.stdout)

        def held(self, result):
            self.assertEqual((result.returncode, result.stdout), (2, b""))
            self.assertEqual(result.stderr, b"Hold. No verified guest quote.\n")

        def quote(self, rev=1, series="ShopTrial", seconds=12, pid="10"):
            return self.run_wp(
                "eval-file",
                SCRIPT,
                pid,
                series,
                str(rev),
                str(int(time.time()) + seconds),
            )

        def injected(self, change):
            # Mutate only the private add-item response after the real Store API
            # callback. A database edit bypassing the options cache runs last.
            code = (
                """add_filter('rest_request_after_callbacks', static function($r,$handler,$request) {
                if ($request->get_route() === '/wc/store/v1/cart/add-item') {
                    $body=json_decode(wp_json_encode($r->get_data()),true,64,JSON_THROW_ON_ERROR);
                    """
                + change
                + """
                    $r->set_data($body);
                }
                return $r;
                }, 100, 3);
                $args=['10','ShopTrial','2',(string)(time()+12)];
                require """
                + json.dumps(str(SCRIPT))
                + ";"
            )
            return self.run_wp("eval", code)

        def check_live(self, rev, total):
            before = self.sessions()
            start = time.time_ns() // 1_000_000
            result = self.quote(rev)
            end = time.time_ns() // 1_000_000
            self.assertEqual((result.returncode, result.stderr), (0, b""))
            self.assertEqual(self.sessions(), before)
            evidence = json.loads(result.stdout.decode("ascii"))
            self.assertEqual(
                set(evidence),
                {"cart", "at", "end", "queries", "sizes", "adds", "series", "rev"},
            )
            self.assertTrue(start <= evidence["at"] <= evidence["end"] <= end)
            self.assertGreater(evidence["queries"], 0)
            self.assertEqual(evidence["adds"], 1)
            self.assertEqual((evidence["rev"], evidence["series"]), (rev, "ShopTrial"))
            control = self.site.cart()
            self.assertEqual(evidence["sizes"], [row[1] for row in control["sizes"]])
            self.assertEqual(evidence["cart"], control["after"])
            self.assertEqual(
                lantern_tag_local.receipt(evidence["cart"])["total"], total
            )

        def test_synthetic_guest_only(self):
            self.site.apply(95000, 5000, 200000, "auto")
            self.held(self.quote())
            self.assertEqual(self.site.read()["rev"], 1)
            for invalid in [
                {"series": "Another"},
                {"rev": "01"},
                {"pid": "11"},
                {"seconds": -1},
                {"seconds": 60},
            ]:
                with self.subTest(invalid=invalid):
                    self.held(self.quote(**invalid))
            self.check_live(1, 100000)
            self.site.apply(97000, 6000, 96000, "auto")
            self.held(self.quote())
            self.assertEqual(self.site.read()["rev"], 2)
            self.held(self.quote())
            self.check_live(2, 97000)
            self.assertEqual(self.injected("").returncode, 0)
            before = self.sessions()
            for change in [
                "$body['errors'][]=[];",
                "$body['coupons'][]=[];",
                "$body['fees'][]=[];",
                "$body['totals']['total_tax']='1';",
                "$body['items'][0]['sku']='LOC02';",
                "$body['items'][]=$body['items'][0];",
                "$body['shipping_rates'][0]['destination']['postcode']='04525';",
                "$body['shipping_rates'][0]['items'][0]['key']='another';",
                "$body['shipping_rates'][0]['shipping_rates'][]=[];",
                "$body['shipping_rates'][0]['shipping_rates'][0]['selected']=false;",
                "$body['shipping_rates'][0]['shipping_rates'][0]['method_id']='flat_rate';",
                """global $wpdb;
                $wpdb->update($wpdb->options, ['option_value'=>serialize(['failed'])],
                    ['option_name'=>'offerwatch_local_tap_dirty_10']);""",
            ]:
                with self.subTest(change=change):
                    self.held(self.injected(change))
            self.assertEqual(self.sessions(), before)
            self.held(self.quote(2))
            self.assertEqual(self.site.apply("orders"), {"count": 0})

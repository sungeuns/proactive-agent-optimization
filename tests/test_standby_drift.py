"""Independent verification of the sale, delivery and stock changes in waiting carts."""

import copy
import hashlib
import json
import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import standby_drift as lab
from tools.sale_times import Invalid

PIN = "277bb59b3e2f79021598fc040684470af12ce2cc36683ead402599b1f4875b4f"
MODES = ("idle", "reset", "catalog", "catalogReset", "cold")
# Ground truth from the plan. Each tuple contains the unit and shipping prices.
AFTER = {
    "same": (9700, 299),
    "feeWithin": (9700, 300),
    "feeOver": (9700, 301),
    "feeDrop": (9700, 299),
    "price": (9701, 299),
    "stock": None,
    "class": (9700, 301),
    "otherZone": (9700, 299),
}


class StandbyDrift(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = lab.OUT.read_bytes()
        cls.data = json.loads(cls.raw)

    def test_plan_identity_order_and_edit_barrier(self):
        self.assertEqual(hashlib.sha256(self.raw).hexdigest(), PIN)
        self.assertEqual(
            self.data["plan"], hashlib.sha256(lab.PLAN.read_bytes()).hexdigest()
        )
        last = 0
        self.assertEqual(len(self.data["stores"]), 2)
        for swapped, shop in enumerate(self.data["stores"]):
            self.assertIs(shop["swapped"], bool(swapped))
            self.assertEqual(shop["orders"], 0)
            order = list(AFTER)[::-1] if swapped else list(AFTER)
            self.assertEqual([c["name"] for c in shop["cases"]], order)
            for case in shop["cases"]:
                self.assertLess(last, case["boot"])
                self.assertLess(case["boot"], case["ready"])
                self.assertLess(case["ready"], case["edited"])
                last = case["edited"]
                self.assertEqual(
                    tuple(case["quotes"]), MODES[::-1] if swapped else MODES
                )
                for start, stop, _ in case["quotes"].values():
                    self.assertLessEqual(last, start)
                    self.assertLess(start, stop)
                    last = stop

    def test_only_planned_field_changes(self):
        for swapped in (False, True):
            for name in AFTER:
                sku, before, after = lab.scenario(name, lab.fixture.roles(swapped))
                i = int(sku[1:]) - 34
                self.assertEqual(before["special"], 301 if name == "feeDrop" else 299)
                self.assertTrue(before["members"][i])
                self.assertEqual(before["prices"][i], 9700)
                self.assertEqual(before["missing"], -1)
                self.assertEqual(before["base"], 301)
                restored = copy.deepcopy(after)
                if name.startswith("fee"):
                    self.assertEqual(restored["special"], AFTER[name][1])
                    restored["special"] = before["special"]
                elif name == "price":
                    self.assertEqual(restored["prices"][i], 9701)
                    restored["prices"][i] = 9700
                elif name == "stock":
                    self.assertEqual(restored["missing"], i)
                    restored["missing"] = -1
                elif name == "class":
                    self.assertIs(restored["members"][i], False)
                    restored["members"][i] = True
                elif name == "otherZone":
                    self.assertEqual(restored["base"], 275)
                    restored["base"] = 301
                self.assertEqual(restored, before)

    def test_reconstruct_all_80_cart_responses(self):
        for swapped, shop in enumerate(self.data["stores"]):
            for case in shop["cases"]:
                name = case["name"]
                sku = (("X38", "X39") if name == "stock" else ("X34", "X40"))[swapped]
                self.assertEqual(case["sku"], sku)
                for mode, (_, _, cart) in case["quotes"].items():
                    with self.subTest(sku=sku, scenario=name, mode=mode):
                        expected = AFTER[name]
                        if mode == "catalog" or (
                            mode == "idle" and name.startswith("fee")
                        ):
                            expected = (9700, 301 if name == "feeDrop" else 299)
                        if expected is None:
                            self.assertEqual(cart["rows"], [[sku, None, None, None]])
                            self.assertEqual(
                                cart["rejected"],
                                [[sku, 400, "woocommerce_rest_product_out_of_stock"]],
                            )
                        else:
                            price, fee = expected
                            self.assertEqual(
                                cart["rows"],
                                [[sku, str(price), str(price + fee), str(fee)]],
                            )
                            self.assertEqual(cart["rejected"], [])

    def test_cost_of_stale_quotes_and_band_check(self):
        expected = {
            "idle": (6, 2, 2, 2, 4),
            "reset": (0, 0, 0, 0, 0),
            "catalog": (12, 6, 2, 4, 10),
            "catalogReset": (0, 0, 0, 0, 0),
        }
        counts = lab.summary(self.data)
        self.assertEqual(counts, self.data["summary"])
        for mode, values in expected.items():
            self.assertEqual(counts[mode]["n"], 16)
            self.assertEqual(
                tuple(
                    counts[mode][k]
                    for k in (
                        "mismatch",
                        "falsePass",
                        "miss",
                        "wrongAmount",
                        "stalePassOldBand",
                    )
                ),
                values,
            )

    def test_invalid_barrier_cold_reference_and_cross_sku_rejected(self):
        for fault in ("early", "cold", "sku", "orders"):
            data = copy.deepcopy(self.data)
            shop = data["stores"][0]
            case = shop["cases"][2]
            if fault == "early":
                case["quotes"]["idle"][0] = case["edited"] - 1
            if fault == "cold":
                case["quotes"]["cold"][2] = case["quotes"]["idle"][2]
            if fault == "sku":
                case["quotes"]["reset"][2]["rows"][0][0] = "X35"
            if fault == "orders":
                shop["orders"] = 1
            with self.subTest(fault=fault), self.assertRaises(Invalid):
                lab.summary(data)


class CacheGuard(unittest.TestCase):
    def test_guard_rejects_external_unsupported_and_failed_runtime_reset(self):
        base, _, php = lab.woo.binaries()
        if not shutil.which(str(php[0])):
            self.skipTest("optional local PHP runtime unavailable")
        # No WP or data store. A stub records whether a reset was attempted.
        script = """
        define('ABSPATH', '/');
        define('WP_HTTP_BLOCK_EXTERNAL', true);
        define('DISABLE_WP_CRON', true);
        function get_current_user_id(){return 0;}
        function wp_get_environment_type(){return 'local';}
        function offerwatch_patch_guard(){}
        function offerwatch_meter_check($ok){if (!$ok) exit(7);}
        function wp_using_ext_object_cache(){return $GLOBALS['trial'] === 'external';}
        function wp_cache_supports($key){return $key === 'flush_runtime' && $GLOBALS['trial'] !== 'unsupported';}
        if ($argv[1] !== 'missing') {
            function wp_cache_flush_runtime(){echo "flush\\n"; return $GLOBALS['trial'] !== 'failed';}
        }
        $trial = $argv[1];
        $role = 'stamp_one';
        $input = ['mode'=>'reset'];
        if ($trial === 'early') $input['sku'] = 'X34';
        require $argv[2];
        echo "quote\\n";
        """
        with TemporaryDirectory() as tmp:
            for trial, code, lines in (
                ("external", 7, []),
                ("early", 7, []),
                ("missing", 7, ["ready"]),
                ("unsupported", 7, ["ready"]),
                ("failed", 7, ["ready", "flush"]),
                ("local", 0, ["ready", "flush", "quote"]),
            ):
                with self.subTest(trial=trial):
                    reply = subprocess.run(
                        [
                            *php,
                            "-r",
                            script,
                            trial,
                            Path(lab.__file__).with_suffix(".php"),
                        ],
                        input=b'{"sku":"X34"}\n',
                        capture_output=True,
                        check=False,
                        cwd=tmp,
                        env=lab.woo.cli_env(Path(tmp), base),
                        timeout=10,
                    )
                    self.assertEqual(reply.returncode, code, reply.stderr)
                    self.assertEqual(reply.stdout.decode().splitlines(), lines)


if __name__ == "__main__":
    unittest.main()

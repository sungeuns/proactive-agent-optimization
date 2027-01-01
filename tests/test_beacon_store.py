"""Check private edit snapshots and the real PHP writer without a server or DB."""

import json
import shutil
import stat
import subprocess
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from optional import beacon_store as lab

BASE, _, CMD = lab.runtime.binaries()


class Fixture(unittest.TestCase):
    def setUp(self):
        self.root = Path(
            self.enterContext(tempfile.TemporaryDirectory(prefix="ow-wc-", dir="/tmp"))
        )
        self.peek = lab.enroll(self.root)
        self.path = self.root / "beacon/state.json"


class Files(Fixture):
    def test_private_and_fresh(self):
        self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.peek()["product"] = 10
        self.assertEqual(self.peek(), {"product": 0, "shipping": 0})
        with self.assertRaises(FileExistsError):
            lab.enroll(self.root)

    def test_no_zero_fallback_for_unreadable_state(self):
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            self.peek()
        copy = self.path.rename(self.root / "copy")
        copy.chmod(0o600)
        with self.assertRaises(FileNotFoundError):
            self.peek()
        self.path.symlink_to(copy)
        with self.assertRaises(OSError):
            self.peek()

    def test_reject_corruption_and_unknown_fields(self):
        for raw in (
            b"",
            b'{"product":1,"shipping":0',
            b'{"product":1,"product":2,"shipping":0}',
            b'{"product":1,"shipping":0,"price":0}',
            b'{"product":-1,"shipping":0}',
            b'{"product":false,"shipping":0}',
            b'{"product":1,"shipping":1.0}',
            b'{"product":1,"shipping":9223372036854775808}',
            b'{"product":1,"shipping":0}' + b" " * 128,
        ):
            self.path.write_bytes(raw)
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.peek()


STUB = r"""
$dir=getenv('OW_LAB');
define('ABSPATH',"$dir/wordpress/");
define('WP_HTTP_BLOCK_EXTERNAL',true);
define('DISABLE_WP_CRON',true);
define('WP_HOME','http://offerwatch.invalid');
define('DB_HOST',"localhost:$dir/store.sock");
function wp_get_environment_type() { global $argv; return $argv[2]; }
function is_multisite() { return false; }
function get_option($name) {
    if ($name!=='ow_methods') exit(3);
    return ['flat_rate'=>2,'free_shipping'=>3];
}
$hooks=[];
function add_action($name,$callback) { global $hooks; $hooks[$name]=$callback; }
require $argv[1];
$events=json_decode(stream_get_contents(STDIN),true,8,JSON_THROW_ON_ERROR);
foreach ($events as [$action,$value]) {
    if (isset($hooks[$action])) $hooks[$action]($value);
}
echo count($hooks);
"""


@unittest.skipUnless(shutil.which(CMD[0]), "PHP CLI not present")
class Writer(Fixture):
    def publish(self, events, environment="local"):
        run = subprocess.run(
            [*CMD, "-r", STUB, "--", str(lab.SOURCE), environment],
            env=lab.runtime.cli_env(self.root, BASE) | {"OW_LAB": str(self.root)},
            input=json.dumps(events).encode(),
            capture_output=True,
            check=True,
            timeout=10,
        )
        self.assertEqual(run.stderr, b"")
        self.assertEqual(run.stdout, b"4" if environment == "local" else b"0")

    def test_only_local_target_and_selected_methods(self):
        events = [
            ("woocommerce_update_product", 11),
            ("added_option", "woocommerce_free_shipping_3_settings"),
            ("updated_option", "woocommerce_flat_rate_2_settings"),
            ("deleted_option", "woocommerce_free_shipping_3_settings"),
        ]
        self.publish(events, "staging")
        self.publish(
            [
                ("woocommerce_update_product", 12),
                ("updated_option", "woocommerce_free_shipping_2_settings"),
                ("updated_option", "woocommerce_flat_rate_5_settings"),
                ("updated_option", "woocommerce_flat_rate_2_settings_more"),
                ("updated_option", "woocommerce_session"),
            ]
        )
        self.assertEqual(self.peek(), {"product": 0, "shipping": 0})
        self.publish(events)
        self.assertEqual(self.peek(), {"product": 1, "shipping": 3})

    def test_concurrent_publication_is_monotone_and_complete(self):
        events = [
            ("woocommerce_update_product", 11),
            ("updated_option", "woocommerce_flat_rate_2_settings"),
        ] * 20
        previous = self.peek()
        with ThreadPoolExecutor(3) as pool:
            jobs = [pool.submit(self.publish, events) for _ in range(3)]
            while any(not job.done() for job in jobs):
                current = self.peek()
                for key in previous:
                    self.assertGreaterEqual(current[key], previous[key])
                self.assertIn(current["product"] - current["shipping"], range(4))
                previous = current
                time.sleep(0.0005)
            for job in jobs:
                job.result()
        self.assertEqual(self.peek(), {"product": 60, "shipping": 60})
        self.assertEqual(
            {p.name for p in self.path.parent.iterdir()}, {"state.json", "writer.lock"}
        )

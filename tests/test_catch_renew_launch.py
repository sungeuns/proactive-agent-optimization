"""Regression tests for the seller link and local enrollment path."""

import io
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_launch as evidence
from optional import catch_renew_launch_kit as kit
from tools import offerwatch_renew_launch as app

api = app.api
origin = "https://shop.invalid"
url = origin + app.MARK + "10.CL-01"


class Launchpad(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.out = []
        self.item = app.wire.Item(
            10, "CL-01", 120000, 120000, 5000, True, None, None, None
        )
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)

    def fetch(self, path):
        self.calls.append(path)
        return api.Page(
            int(time.time()),
            {10: self.item} if path == api.CATALOG else {},
            None,
            False,
        )

    def run_cli(self, cmd, fetch=None, **other):
        args = app.parser().parse_args(cmd)
        return app.execute(args, fetch or self.fetch, self.out.append, limit=1, **other)

    def watch(self, *options, cap="100000", hours="24", link=url):
        return self.run_cli(
            [
                "watch",
                link,
                "--state",
                str(self.home / "state"),
                "--budget",
                cap,
                "--hours",
                hours,
                *options,
            ]
        )

    def test_approved_url(self):
        self.assertEqual(app.decode(url), (origin, 10, "CL-01"))
        for sku in ("x.y", "s_" + "1" * 48, "1.3_0-"):
            self.assertEqual(app.decode(url.replace("CL-01", sku)), (origin, 10, sku))

    def test_bad_url_precedes_io(self):
        for link in [
            url.replace("https", "http"),
            url.replace("shop.", "u@shop."),
            url.replace("shop.invalid", "127.0.0.1"),
            url.replace("shop.", "SHOP."),
            url.replace("catalog", "catalog/"),
            url.replace("catalog", "catalog?x"),
            url.replace("10.", "010."),
            url.replace("10.", "0."),
            url.replace("10.", "2147483648."),
            url.replace("10.", "１０."),
            url.replace("10.", "%31%30."),
            url.replace("CL-01", ""),
            url.replace("CL-01", "A" * 51),
            url.replace("invalid", "invalid:443"),
            url + "\n",
            url + "#1",
            url + "?secret",
            url + "';pwd",
            url + "%20",
            url + "&y",
        ]:
            with self.subTest(link=link), self.assertRaises(ValueError):
                self.watch(link=link)
        self.assertFalse(self.calls)
        self.assertFalse(list(self.home.iterdir()))

    def test_inspect_is_read_only(self):
        self.assertEqual(self.run_cli(["inspect", url]), 0)
        self.assertFalse(list(self.home.iterdir()))
        self.assertEqual(self.calls, [api.CATALOG])
        self.assertEqual(self.out[0]["total_krw"], 125000)

    def test_no_client_fields_on_wire(self):
        with patch.object(
            api, "transport", side_effect=lambda o, p: self.fetch(p)
        ) as tx:
            args = app.parser().parse_args(
                [
                    "watch",
                    url,
                    "--state",
                    str(self.home / "state"),
                    "--budget",
                    "84321",
                    "--hours",
                    "43",
                ]
            )
            self.assertEqual(app.execute(args, output=self.out.append, limit=1), 0)
            self.assertEqual(
                [c.args for c in tx.call_args_list],
                [(origin, api.CATALOG), (origin, api.BULLETIN)],
            )
        self.assertEqual([v["status"] for v in self.out], ["added", "waiting"])
        with app.host.state(self.home / "state", origin) as db:
            self.assertEqual(api.dbops.pending(db, time.time())[0]["cap"], 84321)

    def test_register_only_and_duplicate(self):
        self.assertEqual(self.watch("--register-only"), 0)
        self.assertEqual(self.calls, [api.CATALOG])
        with self.assertRaises(ValueError):
            self.watch()
        self.assertEqual(self.calls, [api.CATALOG, api.CATALOG])

    def test_verify_id_and_sku(self):
        for wrong in (url + "x", url.replace("CL", "cl"), url.replace("10.", "11.")):
            with self.assertRaises(ValueError):
                self.watch(link=wrong)
        self.assertFalse(list(self.home.iterdir()))

    def test_no_conflicting_intent(self):
        for kw in (
            {"hours": "0"},
            {"hours": "721"},
            {"cap": "-1"},
            {"cap": "1000000000000"},
        ):
            with self.assertRaises(ValueError):
                self.watch(**kw)
        with self.assertRaises(ValueError):
            self.watch("--register-only", "--notify")
        self.assertFalse(self.calls)

    def test_no_unavailable_or_current_sale(self):
        with self.assertRaises(ValueError):
            self.watch(cap="125000")
        for item in (
            self.item._replace(stock=False),
            self.item._replace(live=90000, sale=90000),
        ):
            self.item = item
            with self.assertRaises(ValueError):
                self.watch()
        with app.host.state(self.home / "state", origin) as db:
            self.assertEqual(api.dbops.pending(db, time.time()), [])

    def test_empty_not_ready(self):
        self.assertEqual(
            self.run_cli(
                ["check", origin],
                lambda path: api.Page(int(time.time()), {}, None, False),
            ),
            1,
        )
        self.assertEqual(self.out[-1]["status"], "empty")

    def test_inconsistent_and_overflow(self):
        self.assertEqual(self.run_cli(["check", origin]), 0)
        for diff in (
            {"more": True},
            {"next": int(time.time()) + 10},
            {"items": {10: self.item}},
        ):

            def broken(path, delta=diff):
                p = self.fetch(path)
                return p if path == api.CATALOG else p._replace(**delta)

            with self.assertRaises(ValueError):
                self.run_cli(["check", origin], broken)

    def test_private_signal_output(self):
        folder = self.home / "events"
        self.watch("--events", str(folder))
        self.assertEqual([v["status"] for v in self.out], ["added"])
        self.assertEqual(app.host.hint(folder), {"state": "quiet"})

    def test_archive(self):
        with zipfile.ZipFile(io.BytesIO(kit.check())) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.read(kit.SHOP), kit.seller())
            self.assertIn("tools/offerwatch_renew_launch_rank.py", z.namelist())
            self.assertNotIn("offerwatch-bulletin-woo.zip", z.namelist())
        with zipfile.ZipFile(io.BytesIO(kit.seller())) as z:
            self.assertEqual(
                z.namelist(), ["offerwatch-bulletin/offerwatch-bulletin.php"]
            )
            self.assertIn(b"Version: 0.3.0", z.read(z.namelist()[0]))

    def test_audit(self):
        summary = evidence.check()
        self.assertEqual(summary["controls"], 50)
        self.assertEqual(summary["wrong"], 0)

    def test_mutation(self):
        for kind in ("path", "late", "double", "sku", "ui"):
            data = evidence.raw("main")
            good = data["rows"][0]
            if kind == "path":
                data["audit"][0][1] += "?sku=CL-01"
            if kind == "late":
                good["frames"][0][1] = "exact"
            if kind == "double":
                good["logs"]["link"]["events"].append(
                    good["logs"]["link"]["events"][-1]
                )
            if kind == "sku":
                good["logs"]["link"]["events"][-1][1]["sku"] = "CL-02"
            if kind == "ui":
                data["ui"][1]["other"] = url
            with self.subTest(case=kind), self.assertRaises(ValueError):
                evidence.derive(data, False)

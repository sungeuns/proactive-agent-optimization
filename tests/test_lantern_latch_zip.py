"""Run the distributed Latch kit without an install, checkout or network."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import lantern_latch_kit as kit


def public(sku, **changes):
    return {
        "first": 1,
        "item": 1,
        "peaks": [["00000", "99999", [[2, 100001], [4, 100000]]]],
        "seq": 4,
        "series": "FeedExample",
        "sku": sku,
    } | changes


def watch(sku, **changes):
    return {
        "cap": 100000,
        "code": "00000",
        "expected": 4,
        "item": 1,
        "seq": 1,
        "series": "FeedExample",
        "sku": sku,
    } | changes


def jsonl(*rows):
    return b"".join(
        json.dumps(row, sort_keys=True, separators=(",", ":")).encode() + b"\n"
        for row in rows
    )


class LatchZip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.web, cls.archive = kit.build()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cwd = self.root / "work"
        self.cwd.mkdir()
        self.bundle = self.root / "내 실험" / "할인 감시 (1).zip"
        self.bundle.parent.mkdir()
        self.bundle.write_bytes(self.archive)

    def fixture(self, name):
        with zipfile.ZipFile(io.BytesIO(self.archive)) as z:
            return z.read(kit.NAME + "/" + name)

    def command(self, *args, data=b"", program=None, status=0):
        result = subprocess.run(
            [sys.executable, "-I", "-B", *(program or [self.bundle]), *args],
            cwd=self.cwd,
            input=data,
            capture_output=True,
            check=False,
            timeout=15,
        )
        self.assertEqual(result.returncode, status, result.stderr)
        if status:
            self.assertEqual(result.stdout, b"")
            self.assertNotIn(b"Traceback", result.stderr)
            return result.stderr
        self.assertEqual(result.stderr, b"")
        return result.stdout

    def test_demo_works_by_name_or_renamed_without_extracting(self):
        local = self.cwd / kit.ZIP.name
        local.write_bytes(self.archive)
        output = self.command("demo", program=[local.name])
        self.assertEqual(output, self.command("demo"))
        self.assertEqual(list(self.cwd.iterdir()), [local])
        self.assertEqual(list(self.bundle.parent.iterdir()), [self.bundle])
        self.assertEqual(
            json.loads(output),
            {
                "offline": True,
                "may_display": False,
                "sent": 0,
                "history": {
                    "origin": 11,
                    "edits": 25,
                    "result": "recheck",
                    "matched_formats": True,
                },
                "screen": {"99000": "close", "100000": "keep"},
                "replay": {
                    "cases": 9,
                    "first_candidates": 5,
                    "new_candidates": 2,
                    "after_withdrawal": 0,
                    "duplicates": 0,
                },
            },
        )

    def test_offline_without_sockets_or_subprocesses(self):
        guard = """
import runpy, sys
def offline(event, args):
    if event.startswith(("socket.", "subprocess.")) or event == "os.system":
        raise AssertionError(event)
sys.addaudithook(offline)
sys.argv.pop(0)
runpy.run_path(sys.argv[0], run_name="__main__")
"""
        output = self.command("demo", program=["-c", guard, self.bundle])
        self.assertTrue(json.loads(output)["offline"])

    def test_local_publisher_and_watch_agree_across_both_formats(self):
        watch = self.cwd / "관심.json"
        watch.write_bytes(self.fixture("watch.json"))
        for name, args in (("public.json", []), ("public.html", ["--html"])):
            public = self.command("publish", *args, data=self.fixture("route.jsonl"))
            self.assertEqual(public, self.fixture(name))
            checked = self.command("check", watch.name, data=public)
            self.assertEqual(
                json.loads(checked),
                {"origin": 11, "result": "recheck", "may_display": False},
            )
        self.assertEqual(watch.read_bytes(), self.fixture("watch.json"))
        private = json.loads(watch.read_bytes())
        watch.write_text(json.dumps(private | {"cap": 100000}))
        result = self.command("check", watch, data=self.fixture("public.json"))
        self.assertEqual(
            json.loads(result),
            {"origin": None, "result": "no_entry", "may_display": False},
        )

    def test_reject_invalid_input_without_echoing_settings(self):
        watch = self.cwd / "watch.json"
        data = self.fixture("public.json")
        raw = self.fixture("watch.json")
        private = json.loads(raw)
        for settings, table in (
            (json.dumps(private | {"expected": 24}).encode(), data),
            (raw, data + b"\n"),
            (raw, self.fixture("public.html") + b"<script>"),
            (raw, b"x" * 131073),
            (raw, b""),
            (b'{"cap":1,' + raw[1:], data),
            (raw + b" " * 2048, data),
        ):
            watch.write_bytes(settings)
            error = self.command("check", watch, data=table, status=2)
            self.assertNotIn(private["code"].encode(), error)
            self.assertNotIn(str(private["cap"]).encode(), error)

    def test_original_page_and_changed_fixture(self):
        with zipfile.ZipFile(self.bundle) as z:
            z.extractall(self.root)
        kit_dir = self.root / kit.NAME
        self.assertEqual((kit_dir / kit.WEB).read_bytes(), self.web)
        self.assertEqual(self.web, (kit.ROOT / kit.WEB).read_bytes())
        unpacked = [self.root / "__main__.py"]
        self.assertEqual(self.command("demo", program=unpacked), self.command("demo"))
        (kit_dir / "public.html").write_bytes(self.fixture("inside.html"))
        self.command("demo", program=unpacked, status=2)

    def scan(self, settings, catalog, status=0):
        path = self.cwd / "내 목록.jsonl"
        path.write_bytes(settings)
        output = self.command("scan", path, data=catalog, status=status)
        self.assertEqual(path.read_bytes(), settings)
        if status:
            for value in (b"LOC01", b"FeedExample", b"100000", b"PRIVATE"):
                self.assertNotIn(value, output)
            return
        return json.loads(output)

    def test_scan_private_subset_in_any_order_and_single_watch_without_lf(self):
        catalog = jsonl(public("BAG02"), public("CUP03"), public("LOC01"))
        local = jsonl(watch("LOC01"), watch("CUP03", cap=100001))
        expected = {
            "catalog": 3,
            "checked": 2,
            "rechecks": [{"origin": 3, "sku": "LOC01"}],
            "may_display": False,
        }
        self.assertEqual(self.scan(local, catalog), expected)
        single = jsonl(watch("LOC01")).rstrip(b"\n")
        self.assertEqual(self.scan(single, catalog), expected | {"checked": 1})
        self.assertEqual(
            self.scan(jsonl(watch("CUP03", cap=99999)), catalog),
            expected | {"checked": 1, "rechecks": []},
        )

    def test_scan_rejects_invalid_unwatched_tail_atomically(self):
        first = jsonl(public("LOC01"))
        tail = jsonl(public("PRIVATE"))
        bad = [
            public("LOC01"),
            public("loc01"),
            public("A"),
            public("X" * 51),
            public("PRIVATE", series="Other"),
            public("PRIVATE", seq=3, peaks=[["00000", "99999", [[3, 99000]]]]),
            public("PRIVATE", first=2),
            public("PRIVATE", item=2),
            public("PRIVATE", extra=1),
            public("PRIVATE", peaks=[["00000", "99999", [[3, 99000]]]]),
            public("PRIVATE", peaks=[["00000", "99999", [[2, 90000], [4, 90000]]]]),
            public(
                "PRIVATE",
                peaks=[
                    ["00000", "49999", [[4, 100000]]],
                    ["50000", "99999", [[4, 99000]]],
                ],
            ),
        ]
        for suffix in (
            *(jsonl(row) for row in bad),
            tail[:-1],
            tail[:-5],
            tail + b"\n",
            b" " + tail,
            tail.replace(b"\n", b"\r\n"),
            b'{"seq":4,' + tail[1:],
            b"x" * 2049 + b"\n",
            b"null\n",
            b"\xff\n",
        ):
            with self.subTest(tail=suffix[:100]):
                self.scan(jsonl(watch("LOC01")), first + suffix, status=2)
        self.scan(jsonl(watch("LOC01")), b"", status=2)

    def test_scan_rejects_missing_product_and_invalid_private_records(self):
        catalog = jsonl(public("LOC01"), public("PRIVATE"))
        one = jsonl(watch("LOC01"))
        for change in (
            {"sku": "MISSING"},
            {"sku": "LOC01"},
            {"sku": "loc01"},
            {"series": "Other"},
            {"expected": 3},
            {"seq": 2},
            {"item": True},
            {"code": "63122"},
            {"cap": 0},
            {"cap": True},
            {"extra": False},
        ):
            with self.subTest(change=change):
                second = watch("PRIVATE") | change
                self.scan(one + jsonl(second), catalog, status=2)
        for raw in (
            b"",
            b" " + one,
            one + b"\n",
            one + jsonl(watch("PRIVATE"))[:-1],
            b'{"cap":1,' + one[1:],
            b"x" * 2049,
        ):
            self.scan(raw, catalog, status=2)

    def test_scan_real_limit_and_ascii_output_order(self):
        skus = [f"ID{i:04d}" for i in range(1999)] + ["a"]
        stack = [[i, 100033 - i] for i in range(1, 34)]
        catalog = jsonl(
            *(public(sku, seq=33, peaks=[["00000", "99999", stack]]) for sku in skus)
        )
        local = jsonl(*(watch(sku, expected=33) for sku in reversed(skus)))
        self.assertEqual(
            self.scan(local, catalog),
            {
                "catalog": 2000,
                "checked": 2000,
                "rechecks": [{"origin": 33, "sku": sku} for sku in skus],
                "may_display": False,
            },
        )
        self.scan(
            local,
            catalog + jsonl(public("z", seq=33, peaks=[["00000", "99999", stack]])),
            status=2,
        )
        self.scan(local + jsonl(watch("z", expected=33)), catalog, status=2)

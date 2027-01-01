"""Isolated Stream ZIP tests. No approved visit or cart is launched."""

import json
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tools import stream_kit


def wire(obj):
    return (json.dumps(obj, separators=(",", ":")) + "\n").encode()


def millis():
    return time.time_ns() // 1_000_000


LINE = "<p>한국 비회원 1개 · LEAD-B · 배송 포함 100,000원</p>"


def counter_block(packet):
    def kst(t):
        return datetime.fromtimestamp(t // 1000, timezone(timedelta(hours=9))).strftime(
            "%Y-%m-%d %H:%M:%S"
        )

    ready = packet["event"]["ready"]
    expires = packet["event"]["expires"]
    return (
        f'<div class="offerwatch-counter" data-checked="{ready}" data-expires="{expires}">{LINE}'
        "<p>시험 배송지 04524 · 배송비 2,500원 · 추가비 0원 · 쿠폰 없음</p>"
        f"<p>한국 시각 {kst(ready)} 확인 · {kst(expires)}까지 참고 · 결제 전 재확인</p></div>"
    )


class StreamCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.zip = self.root / "stream.zip"
        self.zip.write_bytes(stream_kit.package())
        self.group = self.root / "group"
        self.page = self.root / "product.html"
        self.policy = {
            "origin": "https://offerwatch.invalid",
            "product": [11, "LEAD-B"],
            "until": millis() // 1000 + 300,
        }
        self.user = {
            "origin": self.policy["origin"],
            "item": [11, "LEAD-B", 91234],
            "budget": 4,
            "interval": 2,
            "until": self.policy["until"],
        }

    def cli(self, op, *args, raw=b"", fail=False):
        invocation = [sys.executable, "-IB", self.zip, op]
        if op != "demo":
            invocation.append(self.group)
        result = subprocess.run(
            [*invocation, *args],
            cwd=self.root,
            env={"HOME": str(self.root), "TMPDIR": str(self.root)},
            input=raw,
            capture_output=True,
            timeout=8,
            check=False,
        )
        self.assertEqual(result.returncode, 2 if fail else 0, result.stderr)
        self.assertNotIn(b"Traceback", result.stderr)
        for private in (b"91234", b"private-secret"):
            self.assertNotIn(private, result.stdout + result.stderr)
        if fail:
            self.assertEqual(result.stdout, b"")
        else:
            self.assertEqual(result.stderr, b"")
        return result.stdout

    def start(self):
        self.assertEqual(
            self.cli("start", raw=wire(self.policy)), wire({"active": "inbox"})
        )

    def packet(self, **extras):
        t = millis()
        return {
            "event": {
                "origin": self.policy["origin"],
                "product": self.policy["product"],
                "ready": t,
                "expires": t + 60000,
            }
            | extras,
            "tag": "a" * 32,
        }

    def current(self):
        return json.loads((self.group / "inbox" / "watch.json").read_bytes())["packet"]

    def test_demo(self):
        expected = {
            str(n): {"every": n, "notice": n, "total": 1} for n in (1, 10, 100, 1000)
        }
        self.assertEqual(json.loads(self.cli("demo")), expected)

    def test_registration_scope_and_explicit_grants(self):
        self.cli("start", raw=wire(self.policy | {"cap": 91234}), fail=True)
        self.assertFalse(self.group.exists())
        self.start()
        for flags in ((), ("--guest",)):
            self.cli("join", "one", *flags, raw=wire(self.user), fail=True)
        for bad in (
            {"origin": "https://wrong.invalid"},
            {"item": [12, "LEAD-B", 91234]},
            {"item": [11, "LEAD-C", 91234]},
            {"until": self.policy["until"] + 30},
        ):
            self.cli(
                "join", "one", "--guest-cart", raw=wire(self.user | bad), fail=True
            )
        for op in ("run", "visit"):
            self.cli(op, fail=True)
        self.assertEqual(list((self.group / "members").iterdir()), [])

    def test_member_names_and_separate_private_state(self):
        self.start()
        for name in ("1bad", "../escape", "a" * 33):
            self.cli("join", name, "--guest-cart", raw=wire(self.user), fail=True)
        for name, flags, limit in (("first_A", [], 1), ("b" * 32, ["--twice"], 2)):
            answer = self.cli("join", name, "--guest-cart", *flags, raw=wire(self.user))
            self.assertEqual(answer, wire({"active": True, "limit": limit}))
            path = self.group / "members" / name
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE((path / "watch.json").stat().st_mode), 0o600)
        self.cli("join", "first_A", "--guest-cart", raw=wire(self.user), fail=True)
        self.assertFalse((self.group / "escape").exists())

    def test_store_only_returns_public_receipt_and_replays_it(self):
        self.start()
        self.cli("join", "private-secret", "--guest-cart", raw=wire(self.user))
        raw = wire(self.packet(total=100000))
        for _ in range(2):
            reply = self.cli("store", raw=raw)
            self.assertEqual(reply, wire({"stored": "a" * 32}))
            self.assertEqual(len(reply), 46)
        inbox = (self.group / "inbox" / "watch.json").read_bytes()
        for data in (b"private-secret", b"91234", b"alerts", b"budget"):
            self.assertNotIn(data, inbox)

    def test_packet_framing_scope_and_contamination(self):
        self.start()
        good = wire(self.packet(total=100000))
        padded = good[:-1].ljust(1023) + b"\n"
        for bad in (
            good + good,
            good[:-1],
            b" " + padded,
            wire(self.packet(product=[11, "LEAD-C"])),
            wire(self.packet(ready=millis() + 30000)),
            wire(self.packet(alerts="private-secret")),
            good[:-2] + b',"tag":"private-secret"}\n',
        ):
            self.cli("store", raw=bad, fail=True)
        self.assertIsNone(self.current())
        self.assertEqual(self.cli("store", raw=padded), wire({"stored": "a" * 32}))

    def test_page_revision_and_exact_visible_counter(self):
        self.start()
        packet = self.packet()
        blk = counter_block(packet)
        e = packet["event"]
        for invalid in (
            blk.replace(str(e["ready"]), str(e["ready"] - 1)),
            blk.replace(str(e["expires"]), str(e["expires"] + 1)),
            blk.replace("LEAD-B", "LEAD-C"),
            blk.replace("04524", "10000"),
            blk.replace("한국 시각 ", "한국 시각 2020-01-01 "),
            blk.replace("쿠폰 없음", "회원 쿠폰"),
            blk.replace("2,500원", "100,000원"),
            blk + blk,
            LINE,
        ):
            self.page.write_text(invalid)
            self.cli("store", "--page", self.page, raw=wire(packet), fail=True)
        self.assertIsNone(self.current())
        self.page.write_text(f"<html><body><h1>LEAD-B</h1>{blk}</body></html>")
        self.cli(
            "store", "--page", self.page, raw=wire(self.packet(total=100000)), fail=True
        )
        self.assertEqual(
            self.cli("store", "--page", self.page, raw=wire(packet)),
            wire({"stored": packet["tag"]}),
        )
        self.assertEqual(self.current()["event"], e | {"total": 100000})

    def test_hidden_duplicate_or_disconnected_page_counters(self):
        self.start()
        packet = self.packet()
        block = counter_block(packet)
        invalid = [
            "<!--" + block + "-->" + LINE,
            "<script>" + block + "</script>" + LINE,
            "<template>" + block + "</template>",
            "<noscript>" + block + "</noscript>",
            "<div hidden>" + block + "</div>",
            "<section inert>" + block + "</section>",
            '<section aria-hidden="true">' + block + "</section>",
            '<article style="display: none !important">' + block + "</article>",
            '<article style="visibility: hidden">' + block + "</article>",
            '<article style="opacity:0;">' + block + "</article>",
            block + "<div hidden class=offerwatch-counter>old</div>",
            block.removesuffix("</div>"),
        ]
        for i, doc in enumerate(invalid):
            with self.subTest(case=i):
                self.page.write_text(doc)
                self.cli("store", "--page", self.page, raw=wire(packet), fail=True)
                self.assertIsNone(self.current())

    def test_plain_page_and_file_constraints(self):
        self.start()
        packet = self.packet()
        alias = self.root / "alias"
        alias.symlink_to(self.page)
        self.page.write_text("<h1>LEAD-B</h1>" + "x" * 524288)
        self.cli("store", "--page", self.page, raw=wire(packet), fail=True)
        self.page.write_text("<h1>LEAD-B</h1><p>상품가 97,500원</p>")
        self.cli("store", "--page", alias, raw=wire(packet), fail=True)
        self.cli("store", "--page", self.page, raw=wire(packet))
        self.assertEqual(self.current(), packet)

    def test_individual_stop_and_group_stop(self):
        self.start()
        for name in ("one", "two"):
            self.cli("join", name, "--guest-cart", raw=wire(self.user))
        self.cli("stop", "one")
        path = self.group / "members"
        self.assertEqual(
            json.loads((path / "one/watch.json").read_bytes()), {"stopped": True}
        )
        self.cli("store", raw=wire(self.packet()))
        self.cli("stop")
        self.assertEqual(
            json.loads((self.group / "inbox/watch.json").read_bytes()),
            {"stopped": True},
        )
        self.cli("store", raw=wire(self.packet()), fail=True)
        self.cli("join", "three", "--guest-cart", raw=wire(self.user), fail=True)
        self.assertIn("policy", json.loads((path / "two/watch.json").read_bytes()))
        self.cli("stop", "two")
        self.assertEqual(
            json.loads((path / "two/watch.json").read_bytes()), {"stopped": True}
        )

"""Both pilot wire versions, consent, cue expiry, and file-backed screen evidence."""

import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock

from optional import catch_renew_bulletin as bench
from optional import catch_renew_bulletin_kit as kit
from optional import catch_renew_bulletin_tls as html
from tools import offerwatch_renew_bulletin as b
from tools import offerwatch_renew_bulletin_cli as cli
from tools import offerwatch_renew_bulletin_host as host

T = 1800000000
SITE = "https://shop.example"


def data(n=1, sale=False, more=False, at=T):
    def row(i):
        return [
            i,
            f"CL-{i:02}",
            120000,
            95000 if sale else 120000,
            5000,
            True,
            *([95000, T + 8, T + 12] if sale else [None] * 3),
        ]

    return {
        "v": 1,
        "at": at,
        "next": None,
        "items": [row(i) for i in range(1, n + 1)],
        "more": more,
    }


def page(n=1, sale=False, more=False, at=T, path=b.CATALOG):
    return b.parse(json.dumps(data(n, sale, more, at)).encode(), path)


def choice(i=1):
    return {"id": i, "sku": f"CL-{i:02}", "budget": 100000, "hours": 24}


class Contracts(unittest.TestCase):
    def test_bounds(self):
        for i in (0, 1, 99, 100, 101, 300, 301, 1000):
            p = page(i, True, False, T + 8, b.BULLETIN)
            self.assertEqual(len(p.items), i)
        with self.assertRaises(ValueError):
            page(1001)

    def test_bad_versions(self):
        for change in [
            {"v": True},
            {"at": 1.0},
            {"more": 1},
            {"more": True},
            {"next": T},
            {"next": True},
            {"next": 4102444800},
            {"budget": 12},
        ]:
            with self.assertRaises(ValueError):
                b.parse(json.dumps(data() | change).encode(), b.CATALOG)
        with self.assertRaises(ValueError):
            b.parse(
                b'{"v":1,"v":1,"at":12,"next":null,"items":[],"more":false}', b.CATALOG
            )
        with self.assertRaises(ValueError):
            b.parse(b"a" * (b.MAX_BYTES + 1), b.BULLETIN)

    def test_cross_segment(self):
        for idx, val in [(0, 5), (1, "CL-01"), (1, "cl-02"), (1, "<p>"), (4, False)]:
            rows = data(101)
            rows["items"][-1][idx] = val
            with self.assertRaises(ValueError):
                b.parse(json.dumps(rows).encode(), b.CATALOG)

    def test_active_only(self):
        with self.assertRaises(ValueError):
            page(1, False, False, T, b.BULLETIN)
        for path in [b.BULLETIN, b.CATALOG]:
            with self.assertRaises(ValueError):
                page(1, True, False, T, path)
            bad = data(1, True, False, T + 8)
            bad["items"][0][3] = 120000
            with self.assertRaises(ValueError):
                b.parse(json.dumps(bad).encode(), path)

    def test_overflow(self):
        for n in (0, 299, 301, 1000):
            with self.assertRaises(ValueError):
                page(n, True, True, T + 8, b.BULLETIN)
        compact = page(300, True, True, T + 8, b.BULLETIN)
        full = page(301, False, False, T + 8)
        reader = Mock(side_effect=[compact, full])
        self.assertEqual(b.snapshot(reader, lambda: T + 8), (full, 2))
        self.assertEqual(
            [c.args[0] for c in reader.call_args_list], [b.BULLETIN, b.CATALOG]
        )

    def test_html_roundtrip(self):
        for sale in [True, False]:
            source = data(301, sale, False, T + 8)
            source["items"][0][5] = False
            source["next"] = T + 10
            self.assertEqual(
                html.unpack(html.render(source)),
                b.parse(json.dumps(source).encode(), b.CATALOG),
            )

    def test_clock(self):
        p = page()._replace(next=T + 10)
        self.assertEqual(b.next_read(p, T, T + 11, 300), T + 11)
        self.assertEqual(b.next_read(p, T, T + 1, 9), T + 9)
        for offset in range(30):
            self.assertEqual(
                b.next_read(host.spread(p, offset), T, T + 1, 300), T + 10.35 + offset
            )
        with self.assertRaises(ValueError):
            host.spread(p, 30)

    def test_demo(self):
        got = []
        cli.demo(got.append)
        self.assertEqual(
            [
                (e["sales"], e["reads"], e["total_krw"])
                for e in got
                if e["status"] == "candidate"
            ],
            [(1, 1, 100000), (301, 2, 100000)],
        )

    def test_no_alternate_url(self):
        conn = Mock()
        with self.assertRaises(ValueError):
            b.download(conn, b.BULLETIN + "?sku=1")
        conn.request.assert_not_called()
        conn.close.assert_called_once()


class Personal(unittest.TestCase):
    def setUp(self):
        ctx = ExitStack()
        self.addCleanup(ctx.close)
        self.home = Path(ctx.enter_context(tempfile.TemporaryDirectory()))
        self.db = ctx.enter_context(b.dbops.state(self.home, SITE))

    def test_atomic(self):
        for change in [
            {"budget": True},
            {"sku": "NO"},
            {"id": 1},
            {"hours": 0},
            {"budget": 125000},
            {"owner": "other"},
        ]:
            with self.assertRaises(ValueError):
                b.enroll(self.db, [choice(), choice(2) | change], page(2), T)
            self.assertEqual(b.dbops.pending(self.db, T), [])

    def test_batch(self):
        args = cli.parser().parse_args(["enroll", SITE, "--state", str(self.home)])
        self.assertEqual(args.action, "enroll")
        result = b.enroll(self.db, [choice(i) for i in range(1, 101)], page(100), T)
        self.assertEqual(result["count"], 100)
        with self.assertRaises(ValueError):
            b.enroll(self.db, [choice(101)], page(101), T)
        fetch = Mock(return_value=page(1000, True, False, T + 8, b.BULLETIN))
        events = []
        b.run(self.db, fetch, events.append, 300, clock=lambda: T + 8)
        self.assertEqual(len(events), 100)
        self.assertEqual(fetch.call_count, 1)
        self.assertTrue(all(r["status"] == "candidate" for r in events))
        self.assertFalse(b.dbops.pending(self.db, T + 8))

    def test_overflow_cancel(self):
        b.enroll(self.db, [choice()], page(), T)
        first = page(300, True, True, T + 8, b.BULLETIN)
        for v in [OSError(), page(301, False, False, T + 8)]:
            reader = Mock(side_effect=[first, v])
            output = []
            b.run(self.db, reader, output.append, 300, limit=1, clock=lambda: T + 8)
            self.assertIn(output[0]["status"], ("unavailable", "waiting"))
            self.assertTrue(b.dbops.pending(self.db, T + 8))

    def test_do_not_wait_forever(self):
        b.enroll(self.db, [choice()], page(), T)
        now = [T + 8]

        def slow_fetch(_):
            now[0] += 3.1
            return page(1, True, False, T + 8)

        out = []
        b.run(self.db, slow_fetch, out.append, 30, limit=1, clock=lambda: now[0])
        self.assertEqual(out[0]["status"], "unavailable")

    def test_revoke(self):
        b.enroll(self.db, [choice()], page(), T)

        def revoke(_):
            with b.dbops.state(self.home, SITE) as other:
                b.dbops.remove(other, 1)
            return page(1, True, False, T + 8)

        out = []
        b.run(self.db, revoke, out.append, 30, clock=lambda: T + 8)
        self.assertEqual([e["status"] for e in out], ["waiting"])

    def test_failure_does_not_duplicate(self):
        b.enroll(self.db, [choice()], page(), T)
        out = []
        sender = Mock(side_effect=OSError())
        for _ in range(2):
            b.run(
                self.db,
                Mock(return_value=page(1, True, False, T + 8)),
                out.append,
                30,
                sender,
                clock=lambda: T + 8,
            )
        self.assertEqual([r["status"] for r in out], ["unconfirmed", "empty"])
        self.assertEqual(sender.call_count, 1)

    def test_private_notice(self):
        status = {
            "status": "submitted",
            "sku": "SECRET",
            "total_krw": 70212,
            "until": T + 200,
        }
        host.pulse(self.home, status, lambda: T)
        file = self.home / host.FILE
        self.assertNotIn("SECRET", file.read_text())
        self.assertNotIn("70212", file.read_text())
        self.assertEqual(host.hint(self.home, lambda: T)["state"], "submitted")
        self.assertEqual(host.hint(self.home, lambda: T + 15), host.IDLE)
        self.assertEqual(host.hint(self.home, lambda: T - 1), host.IDLE)
        file.chmod(0o644)
        self.assertEqual(host.hint(self.home, lambda: T), host.IDLE)

    def test_bad_notice(self):
        p = self.home / host.FILE
        p.write_text('{"state":"candidate"}')
        p.chmod(0o600)
        self.assertEqual(host.hint(self.home), host.IDLE)
        p.unlink()
        p.symlink_to(self.home / "watch.sqlite")
        self.assertEqual(host.hint(self.home), host.IDLE)

    def test_serve_does_not_authorize(self):
        s = host.Session(self.home)
        s.phase = "ready"
        self.assertIn(
            "error",
            s.handle(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "buy"},
                }
            ),
        )
        self.assertIn(
            "error",
            s.handle(
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "resources/read",
                    "params": {"uri": "file:///private"},
                }
            ),
        )


class Lab(unittest.TestCase):
    def test_record(self):
        results = bench.check()
        for k in ["base", "wide"]:
            values = results[k]
            self.assertEqual(
                [r["timely"] for r in values["main"].values()], [0, 5, 0, 5]
            )
            self.assertFalse(any(r["timely"] for r in values["cases"]["late"].values()))
            self.assertTrue(all(r["timely"] for r in values["cases"]["long"].values()))
        self.assertEqual(results["wide"]["main"]["bulletin"]["reads"], 10)

    def test_changed_evidence(self):
        for action in ("price", "time", "picture", "registration", "requests"):
            r = bench.raw("wide")["records"][0]
            if action == "price":
                r["lanes"]["timed"]["events"][-1][1]["total_krw"] += 1
            elif action == "time":
                r["start"] += 1
            elif action == "picture":
                r["frames"][18][2] = "wrong"
            elif action == "registration":
                r["add"]["plain"]["reads"][0][-1][2] += 1
            else:
                r["requests"].pop()
            with self.assertRaises(ValueError):
                bench.record(r, True)

    def test_kit(self):
        self.assertEqual(kit.check(), kit.bundle())

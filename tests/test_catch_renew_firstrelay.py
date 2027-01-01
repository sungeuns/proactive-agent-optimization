"""Exercise real wire and persistence boundaries independently of the seller display."""

import json
import subprocess
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_firstrelay as audit
from tools import offerwatch_renew_firstrelay_link as link

relay, cli, codec, watch = link.relay, link.cli, link.codec, link.watch
T = 1900000030


def clock():
    return T * 1000


class Ledger(unittest.TestCase):
    def setUp(self):
        self.d = cli.demo()
        self.first = relay.cut(self.d, 1)

    def test_browser(self):
        def node(flag):
            return subprocess.check_output(
                ["node", "tests/renew-firstrelay-browser.cjs", flag],
                cwd=audit.capture.ROOT,
            )

        raw = node("--sample")
        self.assertEqual(raw, relay.encode(self.d))
        self.assertEqual(
            raw,
            (audit.capture.ROOT / "examples/renew-firstrelay/board.json").read_bytes(),
        )
        cases = node("--cases").splitlines()
        self.assertEqual(len(cases), 3240)
        for line in cases:
            name, limit, delay, intent, register, expected = json.loads(line)
            choices = relay.decisions(
                self.d, register, limit, intent, T + delay, sku=name
            )
            self.assertEqual(choices.get(name, {}).get("reason"), expected, line)

    def test_suffixes(self):
        for n in range(1, 5):
            data = relay.cut(self.d, n)
            for j in range(n + 1):
                part = relay.packet(data, j)
                for k in range(j, n + 1):
                    prior = relay.cut(data, k) if k else None
                    self.assertEqual(relay.merge(prior, part), data)
                    for mode in ("changes", "auto", "dense"):
                        self.assertEqual(
                            codec.read(codec.write(data, j, mode), prior), data
                        )
                if j:
                    missing = relay.cut(data, j - 1) if j > 1 else None
                    with self.assertRaises(ValueError):
                        relay.merge(missing, part)
                    with self.assertRaises(ValueError):
                        codec.read(codec.write(data, j), missing)

    def test_malformed(self):
        valid = self.d
        for key, bad in (
            ("from", False),
            ("to", 4.0),
            ("format", "v2"),
            ("series", "\n"),
            ("shop", None),
            ("until", T),
            ("cookie", "bad"),
        ):
            with self.assertRaises(ValueError):
                relay.validate(valid | {key: bad})
        for edit in (
            [100, "ITEM-0", True],
            [100, "ITEM-0", 1.5],
            [100, "ITEM-0", -1],
            [100, "ITEM-0", 95000],
            [100, "new", 10],
            [999, "ITEM-0", 10],
            [999, "foo", None],
            [999, "foo", 10**9],
            [999, "<div>", 10],
        ):
            invalid = deepcopy(valid)
            invalid["frames"][1][3] = [edit]
            with self.assertRaises(ValueError, msg=edit):
                relay.validate(invalid)
        for changes in ([], [[1, 2, 3, []]], valid["frames"][1:]):
            with self.assertRaises(ValueError):
                relay.validate(valid | {"frames": changes})
        with self.assertRaises(ValueError):
            relay.decode(b'{"from":0,"from":1}')
        with self.assertRaises(ValueError):
            relay.decode(b"[NaN]")

    def test_pack_faults(self):
        blob = codec.write(self.d, 1, "changes")
        message = codec.decompress(blob)
        for j, value in (
            (0, "x"),
            (1, "elsewhere"),
            (2, "different"),
            (3, T),
            (4, 2),
            (5, 3),
            (6, "bad"),
            (7, []),
            (8, "bad"),
        ):
            broken = deepcopy(message)
            broken[j] = value
            with self.assertRaises(ValueError, msg=j):
                codec.read(codec.compress(broken), self.first)
        for j, value in (
            (0, True),
            (3, "x"),
            (4, [[101, "ITEM-8", 1]]),
            (5, [0, 123]),
            (5, [1, False]),
            (5, [200, 999]),
            (5, [2]),
        ):
            broken = deepcopy(message)
            broken[7][0][j] = value
            with self.assertRaises(ValueError):
                codec.read(codec.compress(broken), self.first)

    def test_order_of_positions(self):
        d = deepcopy(self.d)
        for _, _, _, changes in d["frames"]:
            for row in changes:
                if row[0] == 108:
                    row[0] = 3
            changes.sort()
        for start in (0, 1, 2, 3):
            prior = relay.cut(d, start) if start else None
            for kind in ("changes", "dense", "auto"):
                self.assertEqual(codec.read(codec.write(d, start, kind), prior), d)

    def test_readable(self):
        html = cli.tables.render(self.d)
        self.assertEqual(cli.tables.parse(html), self.d)
        for wrong in (
            html + " ",
            html.replace("미상", "품절", 1).replace("</table>", ""),
            html.replace("ITEM-1", "ITEM-0"),
            html.replace("제2판", "제3판"),
        ):
            with self.assertRaises(ValueError):
                cli.tables.parse(wrong)

    def test_source_identity(self):
        item = cli.samples()[0][0]

        def push(d, items, fee=5000):
            return relay.observe(d, items, fee, T, "trial", "winter", 1900000120)

        first = push(None, [item])
        for middle in (
            [],
            [item | {"sku": "changed"}],
            [item | {"id": 200}],
            [item, item],
            [item | {"is_purchasable": False}],
        ):
            d = push(first, middle)
            self.assertEqual(d["frames"][-1][3], [[100, "ITEM-0", None]])
            self.assertEqual(
                relay.decisions(push(d, [item]), 1, 100000, "either", T), {}
            )
        d = push(push(first, [item], 5001), [item])
        self.assertEqual(d["frames"][1][3], [])
        self.assertEqual(
            relay.decisions(d, 1, 100000, "either", T)["ITEM-0"]["reason"], "discount"
        )

    def test_early_registration(self):
        def why(j):
            return relay.decisions(self.d, j, 100000, "either", T, prefix="ITEM-")

        self.assertEqual(why(1)["ITEM-8"]["first"], 2)
        self.assertEqual(why(1)["ITEM-8"]["reason"], "both")
        self.assertFalse("ITEM-8" in why(3))
        self.assertFalse(why(4))


class Device(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "personal.db"
        self.d = cli.demo()
        self.first = relay.cut(self.d, 1)
        watch.start(
            self.path, self.first, 100000, "either", prefix="ITEM-", clock=clock
        )
        self.packet = relay.packet(self.d, 1)

    def test_fork(self):
        prior = watch.load(self.path)
        altered = deepcopy(self.d)
        altered["frames"][0][-1][0][2] = 95002
        for data in (
            altered,
            relay.packet(altered, 1),
            relay.packet(self.d, 2),
            self.d | {"shop": "other"},
            self.d | {"series": "new"},
            self.d | {"until": T + 1},
        ):
            with self.assertRaises(ValueError):
                watch.receive(self.path, data, clock)
            self.assertEqual(prior, watch.load(self.path))
        self.assertEqual(
            len(watch.receive(self.path, self.packet, clock)["candidates"]), 4
        )
        with self.assertRaises(ValueError):
            watch.receive(self.path, self.first, clock)
        self.assertEqual(
            len(watch.receive(self.path, self.packet, clock)["candidates"]), 4
        )
        self.assertFalse(self.path.stat().st_mode & 0o077)

    def test_follow(self):
        path = self.path.parent / "board"

        def write(d):
            path.write_bytes(relay.encode(d))

        write(self.first)
        events = iter((self.first | {"to": 4}, self.d))

        def step(t):
            self.assertEqual(t, 1)
            write(next(events))

        with patch.object(watch, "now", clock):
            changes = list(link.follow(self.path, path, 4, 1, step))
        self.assertEqual(
            [e["action"] for e in changes], ["observing", "hold", "observing"]
        )
        self.assertEqual(len(changes[-1]["candidates"]), 4)
        write(self.first)
        with patch.object(watch, "now", clock):
            self.assertEqual(next(link.follow(self.path, path, 1, 1))["action"], "hold")
        self.assertEqual(watch.load(self.path)["board"], self.d)
        watch.cancel(self.path)
        self.assertEqual(
            next(link.follow(self.path, path, 1, 1))["action"], "cancelled"
        )

    def test_market(self):
        board = self.path.parent / "public"

        def publish(rows, shop="trial", when=T):
            return link.market.publish(
                board, lambda: rows, 5000, lambda: when * 1000, shop, "winter", T + 30
            )

        rows = cli.samples()
        publish(rows[0])
        before = board.read_bytes()
        for args in (
            (rows[1], "other"),
            (rows[1], "trial", T - 1),
            (rows[1], "trial", T + 30),
        ):
            with self.assertRaises(ValueError):
                publish(*args)
            self.assertEqual(before, board.read_bytes())
        publish(rows[1])
        self.assertEqual(link.market.read(board)[0]["to"], 2)
        with self.assertRaises(ValueError):
            link.market.Session(self.path)

    def test_cancel_expiry(self):
        watch.receive(self.path, self.packet, clock)

        def never(*args):
            self.fail(args)

        opts = (self.path, "ITEM-0", never)
        self.assertEqual(
            watch.review(*opts, lambda: self.d["until"] * 1000)["action"], "expired"
        )
        self.assertEqual(
            watch.review(self.path, "ITEM-2", never, clock)["action"], "observing"
        )
        watch.cancel(self.path)
        self.assertEqual(watch.review(*opts, clock)["action"], "cancelled")
        self.assertEqual(watch.receive(self.path, self.d, clock)["action"], "cancelled")
        self.assertEqual(watch.load(self.path), {"active": False})

    def test_recheck(self):
        watch.receive(self.path, self.packet, clock)

        def ask(op, data):
            self.assertEqual(op, "products")
            return relay.encode(cli.samples()[1])

        with self.assertRaises(ValueError):
            watch.review(self.path, "ITEM-0", ask, clock)
        self.assertFalse(watch.load(self.path)["pending"])

    def test_receipts(self):
        watch.receive(self.path, self.packet, clock)
        proof = {
            "sku": "ITEM-8",
            "total": 100000,
            "seq": 4,
            "before_ms": clock() + 2500,
        }

        def ask(op, fields):
            if op == "products":
                return relay.encode(cli.samples()[-1])
            if op == "cart":
                return b"test-only"
            self.assertEqual(op, "show")
            return None

        with patch.object(cli.desk.cart, "confirm", return_value=proof):
            self.assertEqual(
                watch.review(self.path, "ITEM-8", ask, clock)["action"], "pending"
            )
        state = watch.load(self.path)
        p = state["pending"]["ITEM-8"]
        receipt = {k: p[k] for k in ("sku", "ticket", "total", "reason", "seq")} | {
            "shown_ms": clock()
        }

        def recover(value):
            def response(op, data):
                self.assertEqual(op, "lookup")
                return value

            return watch.review(self.path, "ITEM-8", response, lambda: clock() + 3000)

        for change in (
            {"shown_ms": clock() + 2500},
            {"sku": "ITEM-3"},
            {"ticket": "another"},
            {"seq": 4.0},
            {"total": 99999},
        ):
            with self.assertRaises(ValueError):
                recover(receipt | change)
            self.assertEqual(watch.load(self.path), state)
        self.assertEqual(recover(receipt)["action"], "done")
        self.assertEqual(
            watch.review(self.path, "ITEM-8", ask, clock), {"action": "done"}
        )
        self.assertNotIn(
            "ITEM-8", watch.receive(self.path, self.packet, clock)["candidates"]
        )


class Evidence(unittest.TestCase):
    def test_native(self):
        self.assertEqual(audit.check()["total"]["proof"]["shown"], 12)
        for what in ("early", "missing", "price", "gzip", "card", "source", "receipt"):
            source = audit.frozen()
            s = source["stores"][0]
            entry = s["checks"][2]
            steps = entry["ops"]
            if what == "early":
                steps[0]["end"] = s["editions"][1]["end"]
            if what == "missing":
                entry["ops"].pop(4)
            if what == "price":
                s["editions"][1]["witness"][4][5][0][3] = 100000
            if what == "gzip":
                entry["transfers"][1][1] += 1
            if what == "card":
                steps[3]["calls"][2]["card"]["shown"] += 3000
            if what == "source":
                source["sources"] = {}
            if what == "receipt":
                steps[7]["calls"][0]["receipt"]["seq"] = 1
            with self.assertRaises(ValueError):
                audit.summarize(source)

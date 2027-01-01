import copy
import json
import select
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

from optional import catch_field_page as page
from tools import offerwatch_catch_field_cli as cli
from tools import offerwatch_catch_field_probe as probe

cases = cli.cases
app = cases.app


class Matched(unittest.TestCase):
    def test_round_trip_equivalence(self):
        for case in cases.CASES:
            old, latest, *_ = cases.fixture(case)
            for kind in app.LABELS:
                raw = app.render(latest, kind)
                result = app.parse(raw, kind)
                self.assertEqual(result, app.columns(latest, kind.endswith("_id")))
                if not kind.endswith("_id"):
                    self.assertNotIn("episode", str(result))
            self.assertEqual(
                cases.resolve(cases.body(cases.fixture(case), "delta"), old, "delta"),
                latest,
            )

    def test_same_response_conflicting_intent(self):
        for kind in ("html", "jsonld"):
            self.assertEqual(
                cases.body(cases.fixture("rank5"), kind),
                cases.body(cases.fixture("resume"), kind),
            )
            self.assertEqual(
                cases.body(cases.fixture("signal"), kind),
                cases.body(cases.fixture("amend"), kind),
            )
        for kind in ("html_id", "jsonld_id"):
            self.assertNotEqual(
                cases.body(cases.fixture("rank5"), kind),
                cases.body(cases.fixture("resume"), kind),
            )

    def test_ambiguities_are_rejected(self):
        board = cases.fixture("rank10")[1]
        markup = app.render(board, "html_id")
        for text in (
            markup[:-1],
            markup + b"junk",
            b"<!DOCTYPE html>" + markup,
            markup.replace(b"</main>", b"<script>bad</script></main>"),
            markup.replace(b"95,000", b"95,00"),
            markup.replace(b"SKU0000", b"SKU0001"),
            markup.replace(b"+00:00", b"-00:00"),
        ):
            with self.assertRaises(ValueError):
                app.parse(text, "html_id")
        ld = app.render(board, "jsonld_id")
        for raw in (
            ld.replace(b"offerwatch.campaign", b"merchant.sku"),
            ld.replace(b'"price":95000', b'"price":93000,"price":95000'),
            ld.replace(b"KRW", b"USD"),
            ld.replace(b'"Product"', b'"Person"'),
            ld.replace(b'"@context"', b'"copyright"'),
            ld.replace(b"+00:00", b"Z"),
        ):
            with self.assertRaises(ValueError):
                app.parse(raw, "jsonld_id")
        for kind in app.LABELS:
            bad = copy.deepcopy(board)
            bad["offers"][0]["sku"] = "<script>"
            with self.assertRaises(ValueError):
                app.render(bad, kind)

    def test_dates_and_no_private_values(self):
        board = cases.fixture("rank10")[1]
        raw = app.render(board, "jsonld_id")
        item = json.loads(raw)["itemListElement"][0]
        self.assertEqual(
            app.seconds(item["validThrough"]) + 1, board["offers"][0]["end"]
        )
        self.assertNotIn(b"reviewed", raw)
        self.assertNotIn(b"limit", raw)
        self.assertNotIn(b"consent", raw)

    def test_trial_blockers(self):
        for case in cases.BLOCK:
            for kind in cases.MODES:
                self.assertIsNone(cases.simulate(case, kind)["card"])
        for mode in cases.MODES:
            for case in cases.FIRST:
                self.assertEqual(cases.simulate(case, mode)["card"]["total"], 99000)
            self.assertFalse(cases.simulate("urgent", mode)["card"])

    def test_wrong_seller_key(self):
        for kind in ("html_id", "jsonld_id", "delta"):
            self.assertFalse(cases.simulate("stale", kind)["checks"])
            self.assertFalse(cases.simulate("wrong", kind)["card"])
            self.assertTrue(cases.simulate("shared_error", kind)["card"])
        self.assertTrue(cases.simulate("stale", "html")["card"])

    def test_local_consent_binds(self):
        old, new, _, private = cases.fixture("rank4")
        now = new["at"] * 1000 + 20
        for fn in (app.trial, probe.trial):
            got = fn(
                old,
                new,
                dict(private, consent=False),
                5,
                now,
                lambda _: self.fail("unexpected checkout"),
            )
            self.assertEqual(got["checks"], [])
            revoked = fn(
                old,
                new,
                private,
                5,
                now,
                lambda _: {"consent": False, "now": now, "quote": {}},
            )
            self.assertEqual(revoked["checks"], [[cases.SKU, "withdrawn"]])
            for invalid in [
                dict(private, order=[cases.SKU] * 2),
                dict(private, limit=False),
                dict(private, consent=1),
            ]:
                with self.assertRaises(ValueError):
                    fn(old, new, invalid, 1, now, None)
        for bad in (
            dict(new, store="other"),
            dict(new, channel="web"),
            dict(new, at=old["at"]),
        ):
            with self.assertRaises(ValueError):
                app.ranked(old, bad, private, now)
        for when in (now - 21, now + 4980):
            with self.assertRaises(ValueError):
                app.ranked(old, new, private, when)

    def test_replay_scale(self):
        for n in (2, 10, 25, 100):
            for strategy in probe.STRATEGIES:
                b = probe.simulate(n, 1, "rank1", strategy)
                self.assertEqual(
                    b, {"calls": n, "cards": 1 if strategy == "html" else n}
                )
        data = json.loads(page.scale.FILE.read_bytes())
        self.assertTrue(page.scale.verify(data))
        data["trials"][0][-1]["html"]["cards"] += 1
        with self.assertRaises(ValueError):
            page.scale.verify(data)

    def test_screen_rows(self):
        one, two = page.repeat.read()
        for batch in (one, two):
            for kind in cases.MODES:
                total = page.repeat.first.summarize(batch, cases.MAIN)[kind]
                self.assertEqual(total["hit"], 1 if kind in ("html", "jsonld") else 10)
                self.assertEqual(total["checks"], 55 if kind == "all" else 10)
                self.assertEqual(total["wrong"], 0)
                self.assertEqual(sum(batch[k][kind]["hit"] for k in cases.FIRST), 3)
        self.assertEqual(one["first_last"]["html"]["unknown"], 1)
        self.assertEqual(one["first_last"]["html"]["strict"], 0)
        self.assertEqual(two["first_last"]["html"]["strict"], 1)

    def test_screen_tamper(self):
        for field in ("bytes", "sha256", "received"):
            doc = json.loads(page.run.FILE.read_bytes())
            doc["waves"][0]["logs"]["html"]["read"][field] = 0
            with self.assertRaises(ValueError):
                page.repeat.first.verify(doc)


class Portable(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.home = Path(d.name)
        self.zip = self.home / page.ARCHIVE
        self.zip.write_bytes(page.package())
        self.cmd = [sys.executable, "-I", "-B", str(self.zip)]

    def invoke(self, *args, fail=False):
        p = subprocess.run(
            self.cmd + list(args),
            timeout=12,
            capture_output=True,
            cwd=self.home,
            check=False,
        )
        self.assertEqual(p.returncode, 2 if fail else 0, p.stderr)
        if fail:
            self.assertFalse(p.stdout)
            self.assertNotIn(b"secret", p.stderr)
            return None
        return json.loads(p.stdout)

    def test_examples(self):
        with zipfile.ZipFile(self.zip) as z:
            self.assertIsNone(z.testzip())
            z.extractall(self.home)
        self.assertEqual(self.invoke("demo")["removed"], "spent")
        self.assertEqual(self.invoke("budget", "10", "1", "rank1")["html"]["cards"], 1)
        pub = self.invoke(
            "publish-profile", "pub.db", "html_id", "samples/html_id.html"
        )
        self.assertEqual(
            self.invoke(
                "publish-profile", "pub.db", "jsonld_id", "samples/jsonld_id.json"
            ),
            pub,
        )
        self.invoke("publish-profile", "pub.db", "html", "samples/html.html", fail=True)
        self.invoke("publish-profile", "pub.db", "html_id", "secret", fail=True)
        self.assertIsNone(self.invoke("compare", "rank10")["html"]["card"])

    def test_manual_sync_before_change_signal(self):
        shop, device = self.home / "shop", self.home / "watcher"
        board = cli.api.example(0)
        board["at"] = int(time.time()) - 1
        for row in board["offers"]:
            row.update(start=board["at"] - 60, end=board["at"] + 60)
        board["offers"][0]["price"] = 120000
        cli.sync.publish(shop, board)
        cli.api.transfer(shop, device, first=True)
        cli.watch.follow(device, "P001", 100000, cli.watch.clock())
        with cli.watch.session(shop) as client:
            self.assertFalse(client.consume(device, True, 3)["local"]["requests"])
            board["at"] += 1
            board["offers"][0]["price"] = 99000
            cli.sync.publish(shop, board)
            cli.sync.pull(device, shop)
            result = client.consume(device, timeout=2)
            self.assertEqual(result["kind"], "same")
            self.assertEqual([r["sku"] for r in result["local"]["requests"]], ["P001"])
            client.dirty = True
            with self.assertRaises(TimeoutError):
                client.consume(device, timeout=0.3)

    def test_disconnected_withdrawal_before_confirmation(self):
        shop, device = self.home / "shop", self.home / "private"
        t = int(time.time()) - 2
        boards = [cli.api.example(i) for i in (0, 1, 3)]
        for n, board in enumerate(boards):
            board["at"] = t + n
            for row in board["offers"]:
                row.update(start=t - 50, end=t + 50)
        cli.sync.publish(shop, boards[0])
        cli.api.transfer(shop, device, first=True)
        cli.sync.device(
            device, "arm", {"sku": "P001", "limit": 100000, "now": cli.watch.clock()}
        )
        cli.sync.publish(shop, boards[1])
        with cli.watch.session(shop) as client:
            (req,) = client.consume(device, True, 3)["local"]["requests"]
        quote = {k: boards[1][k] for k in app.SCOPE}
        quote.update(
            {
                k: boards[1]["offers"][0][k]
                for k in ("sku", "episode", "end", "price", "active")
            }
        )
        quote.update(stock=True, fee=0, checked_ms=cli.watch.clock())
        (self.home / "quote").write_bytes(cli.agent.encode(quote))
        cli.sync.publish(shop, boards[2])
        params = ("private", "P001", str(req["ticket"]), "quote")
        self.invoke("confirm", *params, fail=True)
        self.invoke("confirm", "absent", *params, fail=True)
        self.assertEqual(self.invoke("confirm", "shop", *params), {"status": "refresh"})
        cli.sync.pull(device, shop)
        self.assertEqual(self.invoke("confirm", "shop", *params), {"status": "spent"})

    def test_live_changes_and_revocation(self):
        shop = self.home / "public"
        buyer = self.home / "private"
        initial = cli.api.example(0)
        t = int(time.time()) - 2
        initial["at"] = t
        for row in initial["offers"]:
            row.update(start=t - 100, end=t + 60)
        initial["offers"][0]["price"] = 120000
        initial["offers"].pop(1)
        cli.sync.publish(shop, initial)
        self.invoke("start", "public", "private")
        self.invoke("follow", "private", "P001", "100000")
        self.invoke("follow", "private", "P002", "100000")
        self.invoke("follow", "private", "P003", "100000", fail=True)
        with subprocess.Popen(
            self.cmd + ["listen", "public", "private"],
            cwd=self.home,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        ) as proc:

            def take():
                self.assertTrue(select.select([proc.stdout], [], [], 6)[0])
                data = proc.stdout.readline()
                self.assertTrue(data)
                self.assertNotIn(b"100000", data)
                return json.loads(data)["local"]["requests"]

            try:
                self.assertFalse(take())
                second = copy.deepcopy(initial)
                second["at"] = t + 1
                second["offers"][0]["price"] = 99000
                second["offers"].insert(1, dict(second["offers"][0], sku="P002"))
                cli.sync.publish(shop, second)
                found = take()
                self.assertEqual([x["sku"] for x in found], ["P001", "P002"])
                self.invoke("cancel", "private", "P001")
                cli.sync.publish(shop, dict(initial, at=t + 2))
                self.assertFalse(take())
                self.assertEqual(cli.sync.local(buyer)["at"], t + 2)
                for request in found:
                    req = {k: v for k, v in request.items() if k != "status"}
                    self.assertEqual(
                        cli.sync.device(
                            buyer, "confirm", dict(req, quote={}, now=cli.watch.clock())
                        )["status"],
                        "spent",
                    )
            finally:
                if proc.poll() is None:
                    proc.send_signal(signal.SIGINT)
                proc.wait(timeout=5)
        self.assertEqual(proc.returncode, 130)

    def test_split_and_joined_lines(self):
        import os

        raw, write = os.pipe()
        with os.fdopen(raw, "rb", 0) as inp, os.fdopen(write, "wb", 0) as out:
            reader = cli.watch.Reader(type("P", (), {"stdout": inp})())
            out.write(b'{"jsonrpc":"2.0",')
            with self.assertRaises(TimeoutError):
                reader.receive(time.monotonic() + 0.03)
            out.write(b'"id":1}\n{"jsonrpc":"2.0","id":2}\n')
            self.assertEqual(reader.receive(None)["id"], 1)
            self.assertEqual(reader.receive(None)["id"], 2)

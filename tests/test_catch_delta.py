import concurrent.futures
import contextlib
import json
import random
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from optional import catch_delta as lab
from tools import offerwatch_catch_delta as api
from tools import offerwatch_catch_delta_cli as cli

T = lab.T * 1000


class Changes(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / "shop ?#.db"
        self.device = self.root / "private.db"
        self.first = lab.board(100, 0)
        self.second = lab.board(100, 1, 1)
        self.base = api.publish(self.source, self.first)
        self.reply = api.answer(self.source)
        api.initialize(self.device, self.reply)

    def arm(self, sku=lab.SKU):
        self.assertEqual(
            api.device(self.device, "arm", {"sku": sku, "limit": 100000, "now": T})[
                "status"
            ],
            "watching",
        )

    def inspect(self, now=1020):
        return api.device(self.device, "inspect", {"now": T + now})["requests"]

    def change(self):
        api.publish(self.source, self.second)
        return api.answer(self.source, self.base)

    def confirm(self, event, when=1080):
        quote = lab.quote(self.second, event["sku"], T + 1050)
        return api.device(
            self.device,
            "confirm",
            {
                "sku": event["sku"],
                "ticket": event["ticket"],
                "quote": quote,
                "now": T + when,
            },
        )["status"]

    def test_random_histories_reconstruct_from_every_retained_base(self):
        seed = random.Random(664)
        history = [self.first]
        for tick in range(1, 33):
            last = history[-1]
            current = api.canonical(api.agent.read(api.agent.encode(last)))
            current["at"] += 1
            for _ in range(seed.randint(0, 15)):
                row = seed.choice(current["offers"])
                row["episode"] = lab.label(seed.randint(0, 50), tick, False)
                row["price"] = seed.randint(95000, 101000)
                row["active"] = seed.choice([False, True])
            if tick % 3 == 0:
                current["offers"].pop()
            if tick % 4 == 0:
                current["offers"].append(
                    dict(current["offers"][0], sku="W" + str(tick))
                )
            current = api.canonical(current)
            api.publish(self.source, current, keep=6)
            for old in history[-8:]:
                packet = api.answer(self.source, api.stamp(old))
                self.assertEqual(api.restore(old, packet), current)
                self.assertLessEqual(api.cost(packet), api.cost(api.packed(current)))
                if current["at"] - old["at"] >= 6:
                    self.assertEqual(packet["kind"], "full")
            history.append(current)

    def test_obsolete_and_unknown_base(self):
        self.change()
        api.publish(self.source, lab.board(100, 2, 2), keep=2)
        for key in (self.base, "f" * 64, None):
            self.assertEqual(api.answer(self.source, key)["kind"], "full")
        self.assertEqual(api.pull(self.device, self.source)["kind"], "full")
        self.assertEqual(api.pull(self.device, self.source)["kind"], "same")

    def test_noncanonical_input_and_time(self):
        self.assertEqual(
            api.publish(
                self.source, dict(self.first, offers=self.first["offers"][::-1])
            ),
            self.base,
        )
        with self.assertRaises(ValueError):
            api.publish(self.source, dict(self.second, at=lab.T))
        for wrong in (
            dict(self.second, store="other"),
            dict(self.second, channel="web"),
            dict(self.second, limit=1),
            dict(self.second, offers=self.second["offers"][:1] * 2),
        ):
            with self.assertRaises(ValueError):
                api.publish(self.source, wrong)
        with self.assertRaises(ValueError):
            api.publish(self.source, self.second, True)
        self.change()
        with self.assertRaises(ValueError):
            api.publish(self.source, self.first)
        for key in ("0" * 63, 1, False, "x" * 64):
            with self.assertRaises(ValueError):
                api.answer(self.source, key)

    def test_bad_patch_never_applied(self):
        patch = self.change()
        self.assertEqual(patch["kind"], "delta")
        row = patch["upsert"][0]
        for edit in (
            {"remove": ["MISSING"]},
            {"upsert": []},
            {"version": True},
            {"at": True},
            {"base": "a" * 64},
            {"token": self.base},
            {"upsert": [row, row]},
            {"remove": [row["sku"]]},
            {"private": True},
            {"upsert": [row, self.first["offers"][1]]},
            {"upsert": [dict(row, at=1)]},
        ):
            with self.assertRaises(ValueError):
                api.restore(self.first, dict(patch, **edit))
        with self.assertRaises(ValueError):
            api.restore(None, patch)
        with self.assertRaises(ValueError):
            api.restore(self.first, api.packed(dict(self.second, at=lab.T)))
        self.assertEqual(api.restore(self.first, patch), self.second)

    def test_deleted_then_returned_as_same_is_not_new(self):
        self.arm()
        api.publish(self.source, dict(self.second, offers=[]))
        api.pull(self.device, self.source)
        self.assertEqual(self.inspect(), [])
        api.publish(self.source, dict(self.first, at=lab.T + 2))
        api.pull(self.device, self.source)
        self.assertEqual(self.inspect(2100), [])

    def test_source_and_device_files_are_distinct(self):
        with self.assertRaises(ValueError):
            api.publish(self.device, self.first)
        with self.assertRaises(ValueError):
            api.initialize(self.source, self.reply)
        link = self.root / "link"
        link.symlink_to(self.device)
        with self.assertRaises(ValueError):
            api.cursor(link)

    def test_unreadable_base_requires_full(self):
        self.arm()
        p = self.change()
        with contextlib.closing(sqlite3.connect(self.device)) as db, db:
            db.execute("UPDATE device SET body=?", (b"corrupt",))
        self.assertIsNone(api.cursor(self.device))
        with self.assertRaises(ValueError):
            api.install(self.device, p)
        with self.assertRaises(ValueError):
            api.install(self.device, api.packed(dict(self.second, store="another")))
        self.assertEqual(api.pull(self.device, self.source)["kind"], "full")
        self.assertEqual(len(self.inspect()), 1)

    def test_out_of_order_response_invalidates_quote(self):
        self.arm()
        api.install(self.device, self.change())
        event = self.inspect()[0]
        with self.assertRaises(ValueError):
            api.install(self.device, self.reply)
        with self.assertRaises(ValueError):
            self.inspect()
        with self.assertRaises(ValueError):
            api.install(self.device, self.reply)
        api.pull(self.device, self.source)
        self.assertEqual(self.confirm(event), "spent")
        self.assertEqual(self.confirm(self.inspect(1030)[0]), "local_card")

    def test_ticket_consumption_survives_restart_and_cancel(self):
        self.arm()
        api.install(self.device, self.change())
        event = self.inspect()[0]
        self.assertEqual(
            api.device(self.device, "cancel", {"sku": lab.SKU})["status"], "withdrawn"
        )
        self.assertEqual(self.confirm(event), "spent")
        self.assertEqual(self.inspect(1050), [])

    def test_parallel_confirm_and_publish(self):
        self.arm()
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            outcomes = list(
                pool.map(lambda _: api.publish(self.source, self.second), range(16))
            )
            self.assertEqual(len(set(outcomes)), 1)
            api.pull(self.device, self.source)
            event = self.inspect()[0]
            results = list(pool.map(self.confirm, [event] * 16))
        self.assertEqual(results.count("local_card"), 1)
        self.assertEqual(results.count("spent"), 15)

    def test_clock_and_no_change(self):
        self.arm()
        api.install(self.device, self.change())
        event = self.inspect()[0]
        self.assertEqual(api.pull(self.device, self.source)["kind"], "same")
        self.assertEqual(
            api.device(self.device, "inspect", {"now": T + 6000})["status"], "refresh"
        )
        self.assertEqual(self.confirm(event), "spent")
        self.assertEqual(
            api.device(self.device, "inspect", {"now": T + 999})["status"], "refresh"
        )

    def test_separate_watches_and_private_data(self):
        self.arm()
        self.arm("P0001")
        self.second = lab.board(100, 1, 2)
        api.publish(self.source, self.second)
        api.pull(self.device, self.source)
        a, b = self.inspect()
        self.assertEqual(self.confirm(a), "local_card")
        self.assertEqual(self.confirm(b), "local_card")
        self.assertFalse(self.inspect(1090))
        for key in (b"limit", b"pending", b"reviewed", b"ticket"):
            self.assertNotIn(key, self.source.read_bytes())

    def test_replay(self):
        data = json.loads(lab.FILE.read_bytes())
        self.assertTrue(lab.verify(data))
        self.assertEqual(
            sum(r["adaptive"]["status"] == "local_card" for r in data["cases"]),
            len(lab.TARGET),
        )
        self.assertEqual(len(data["scale"]), 18)

    def test_zipapp(self):
        from optional import catch_delta_page as page

        kit = self.root / page.ARCHIVE
        kit.write_bytes(page.package())

        def cmd(*args, fail=False):
            p = subprocess.run(
                [sys.executable, "-I", "-B", kit, *args],
                capture_output=True,
                cwd=self.root,
                check=False,
                timeout=15,
            )
            self.assertEqual(p.returncode, 2 if fail else 0, p.stderr)
            if fail:
                self.assertFalse(p.stdout)
                self.assertNotIn(b"secret", p.stderr)
                return None
            return json.loads(p.stdout)

        self.assertEqual(cmd("demo")["old_request"], "spent")
        for index in range(4):
            name = f"b{index}.json"
            (self.root / name).write_text(json.dumps(cmd("sample", str(index))))
            cmd("publish-complete", "source.db", name)
            if index == 0:
                self.assertEqual(cmd("start", "source.db", "client.db")["kind"], "full")
                self.assertEqual(
                    cmd("sync-poll", "source.db", "client.db")["kind"], "same"
                )
            if index == 2:
                self.assertEqual(cmd("sync", "source.db", "client.db")["kind"], "delta")
        self.assertEqual(cmd("sync-full", "source.db", "client.db")["kind"], "full")
        self.assertEqual(cmd("show", "client.db"), cli.example(3))
        cmd("publish-complete", "source.db", "secret.json", fail=True)

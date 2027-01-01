"""Public file exchange under delayed, malformed, concurrent and cold reads."""

import json
import random
import subprocess
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import offerwatch_catch_follow as f
from tools import offerwatch_catch_pages as p
from tools.offerwatch_catch_local import export_pages

WATCH = {"sku": "BOOK", "series": "Store", "cap": 100, "stop": 700000}
ROOT = Path(__file__).resolve().parents[1]


def file_for(values):
    lines = ["hour,sku,total"]
    for i, amount in enumerate(values):
        lines.append(f"{i},PEN,20")
        if amount is not None:
            lines.append(f"{i},BOOK,{amount}")
    return export_pages("Store", "100", ("\n".join(lines) + "\n").encode()).decode()


def end(n):
    return 100 + (n - 1) * 3600


def sync(values, now=None):
    t = end(len(values))
    return ["sync", now or t, t, file_for(values)]


class Follow(unittest.TestCase):
    def setUp(self):
        space = TemporaryDirectory()
        self.addCleanup(space.cleanup)
        self.db = Path(space.name).resolve() / "one.db"
        self.a = [99] * 4
        self.b = self.a + [120, 99]
        self.call(sync(self.a), WATCH)

    def call(self, event, watch=None):
        return f.handle(self.db, event, watch)

    def test_whole_week(self):
        data = self.a + [99] * 162 + [120, 99]
        for n in (5, 126, 127, 128, 129, 167, 168):
            self.assertEqual(self.call(sync(data[:n])), f.view("stored"))
        t = end(168)
        self.assertEqual(self.call(["status", t, t]), f.view("review"))
        expected = f.view("review", observed=t, total=99, over_at=t - 3600)
        self.assertEqual(self.call(["peek", t, t]), expected)
        self.assertEqual(self.call(["take", t, t]), expected)
        self.assertEqual(self.call(sync(data)), f.view("replay"))
        self.assertEqual(self.call(["take", t, t]), f.view("empty"))

    def test_same_end_history_and_atomic_rollback(self):
        original = self.db.read_bytes()
        op, now, t, raw = sync(self.b)
        rows = raw.splitlines(keepends=True)
        for bad in [
            raw[:-1],
            raw + "\n",
            raw.replace("\n", "\r\n"),
            raw.replace("20]", "22]", 1),
            "".join(rows[:4] + rows[-1:]),
            raw.replace("Store", "Other", 1),
            raw.replace("99]", "98]", 1),
            raw.replace('["BOOK",99]]]', '["BOOK",99],["PEN",20]]]', 1),
            raw.replace('["BOOK",120]', '["BOOK",120],["PEN",20]'),
            raw.replace('["BOOK",120]', '["BOOK",120],["X",null]'),
            raw.replace("120]", "99]"),
            raw.replace("\n", "\n ", 1),
            raw + "{}\n",
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.call([op, now, t, bad])
            self.assertEqual(self.db.read_bytes(), original)
        self.assertEqual(self.call(sync(self.b)), f.view("stored"))
        before = self.db.read_bytes()
        with self.assertRaises(ValueError):
            self.call([op, now, t, raw.replace("120]", "130]")])
        self.assertEqual(before, self.db.read_bytes())

    def test_boundaries_and_local_clock(self):
        self.call(sync(self.b))
        t = end(6)
        self.assertEqual(self.call(["peek", t + 7200, t])["status"], "review")
        self.assertEqual(self.call(["peek", t + 7201, t]), f.view("empty"))
        with self.assertRaises(ValueError):
            self.call(["take", t, t])
        with self.assertRaises(ValueError):
            self.call(["take", t + 7300, t + 1])
        self.assertEqual(self.call(["take", 700000, t]), f.view("expired"))
        self.assertEqual(self.call(sync(self.b)), f.view("expired"))

    def test_private_terminal_and_two_consumers(self):
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o600)
        self.call(sync(self.b))
        takes = [["take", end(6), end(6)]] * 2
        with ThreadPoolExecutor(max_workers=2) as ex:
            self.assertEqual(
                sorted(d["status"] for d in ex.map(self.call, takes)),
                ["empty", "review"],
            )
        self.assertEqual(self.call(["withdraw"]), f.view("withdrawn"))
        self.assertNotIn(b"BOOK", self.db.read_bytes())
        self.assertEqual(self.call(sync(self.b)), f.view("withdrawn"))
        with self.assertRaises(FileExistsError):
            self.call(sync(self.a), WATCH)
        self.db.chmod(0o644)
        with self.assertRaises(ValueError):
            self.call(sync(self.b))

    def test_first_contact_and_observation_gaps(self):
        for first, tail, expected in [
            ([99] * 4, [120, 99], "review"),
            ([120] * 4, [None, 99], "empty"),
            ([None] * 4, [120, 99], "empty"),
            ([99, 99, None, None], [120, 99], "review"),
            ([99, 120, 100, 99], [99, 99], "empty"),
            ([120] * 4, [100, 99], "review"),
        ]:
            state, _ = f.step(None, WATCH, sync(first))
            self.assertIsNone(state["reader"]["inner"]["pending"])
            state, _ = f.step(state, WATCH, sync(first + tail))
            self.assertEqual(
                f.step(state, WATCH, ["peek", end(6), end(6)])[1]["status"], expected
            )

    def test_guardrails(self):
        extra = p.publish("Store", [[end(168), {}], [end(169), {}]])
        raw = file_for([99] * 168) + extra.decode() + "\n"
        for event in [
            ["sync", end(169), end(169), raw],
            ["sync", 10, 20, "x"],
            ["status", True, 1],
            ["withdraw", 0],
            ["take", 1, 1],
            ["sync", 20, 20, None],
        ]:
            with self.assertRaises(ValueError):
                self.call(event)
        for name in ["sku", "cap", "series", "stop"]:
            with self.assertRaises(ValueError):
                f.step(None, WATCH | {name: False}, sync(self.a))

    def test_differential_batched_histories(self):
        rng = random.Random(220)
        cases = []
        expected = []
        for _ in range(300):
            quotes = [rng.choice([None, 90, 100, 120, 130]) for _ in range(24)]
            raw = file_for(quotes).splitlines(keepends=True)
            events = []
            state = None
            n = 4
            while n <= len(raw):
                now = end(n) + rng.choice([0, 1, 3599])
                for event in [
                    ["sync", now, end(n), "".join(raw[:n])],
                    [rng.choice(["peek", "take"]), now, end(n)],
                ]:
                    events.append(event)
                    state, reply = f.step(state, WATCH, event)
                    expected.append(
                        {
                            k: v
                            for k, v in reply.items()
                            if k not in ("may_display", "scheduled", "sent")
                        }
                    )
                n += rng.randint(1, 5)
            cases.append(events)
        code = """
        const api=require("./docs/catch-follow.js");
        const {watch,cases}=JSON.parse(require("node:fs").readFileSync(0,"utf8"));
        const replies=[];
        for(const events of cases){
            let state=null;
            for(const event of events){
                const r=api.step(state,watch,event);
                state=r.state;
                replies.push(r.reply);
            }
        }
        process.stdout.write(JSON.stringify(replies));
        """
        proc = subprocess.run(
            ["node", "-e", code],
            cwd=ROOT,
            input=json.dumps({"watch": WATCH, "cases": cases}),
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        self.assertEqual(json.loads(proc.stdout), expected)

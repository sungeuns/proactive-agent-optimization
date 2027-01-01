import copy
import json
import unittest

from optional import catch_renew_postmark as lab
from optional import catch_renew_postmark_merge as replay
from tools.offerwatch_renew_postmark_merge import Stream


class Evidence(unittest.TestCase):
    def test_replay(self):
        csv, report = lab.payload()
        self.assertEqual(csv, lab.CSV.read_bytes())
        self.assertEqual(report, lab.OUT.read_bytes())
        result = json.loads(report)
        self.assertEqual(
            [result[k] for k in ("jobs", "posts", "guestChecks")], [88, 192, 208]
        )
        self.assertEqual(result["diagnosis"]["rows"], 260)
        self.assertEqual(result["diagnosis"]["cases"], 26)
        self.assertEqual(
            [result["summary"][k]["outcomes"]["shown"] for k in lab.ROUTES],
            [16, 20, 23, 28, 20],
        )
        self.assertEqual(result["summary"]["latest"]["outcomes"]["wrong"], 8)
        self.assertEqual(result["summary"]["direct"]["outcomes"]["unknown"], 1)

    def test_tamper(self):
        source = lab.read("first")
        for change in (
            lambda c: c["packets"][-1].update(http=503),
            lambda c: c["packets"][0].update(arm="other"),
            lambda c: c["packets"][-2].update(prior=None),
            lambda c: c["packets"][1]["record"].__setitem__(2, 100000),
            lambda c: c["final"]["updates"][0].__setitem__(0, 6),
            lambda c: c["fresh"][2]["bill"].update(total=1),
            lambda c: c["frames"][5][1].__setitem__(1, "other"),
            lambda c: c["lanes"][0].update(source=None),
            lambda c: c["drain"]["workers"][0].__setitem__(1, 0),
            lambda c: c["rise"].update(orders=[0, 0]),
        ):
            bad = copy.deepcopy(source)
            change(bad["runs"][0])
            with self.assertRaises(ValueError):
                lab.audit(bad, "first")

    def test_partial_frames_are_not_a_success(self):
        case = lab.read("repeat")["runs"]
        r = next(c for c in case if c["scene"] == "stalled")
        device = next(
            x for x in r["lanes"] if x["method"] == "direct" and x["format"] == "html"
        )
        self.assertEqual(
            lab.screen(device, r, True), ("unknown", ["", "", "", "unknown"])
        )

    def test_matching_markup(self):
        for c in lab.read("first")["runs"]:
            for method in lab.ROUTES:
                entries = []
                for fmt in ("html", "json"):
                    raw = lab.plan.body(
                        c["packets"], c["final"]["updates"][0][0], fmt, method
                    )
                    entries.append(lab.plan.a.decode(raw) if raw else None)
                self.assertEqual(*entries)

    def test_merge(self):
        data = replay.payload()
        self.assertEqual(data, replay.OUT.read_bytes())
        stats = json.loads(data)["trials"]
        self.assertEqual(
            [stats[k].get("bill_claimed", 0) for k in replay.TRIALS],
            [20, 28, 32, 32, 32, 20, 0, 0],
        )
        for trial in stats.values():
            self.assertEqual(trial.get("bill_claimed"), trial.get("replay_suppressed"))
        self.assertGreater(stats["reordered"]["stream_older"], 0)
        self.assertGreater(stats["duplicate"]["stream_duplicate"], 500)


class CombinedDelivery(unittest.TestCase):
    def setUp(self):
        self.stream = Stream()
        self.one = [1, 1200, 105000, 1]
        self.two = [2, 3000, 100000, 1]
        self.event = {
            "http": 204,
            "at": 3100,
            "current": self.two,
            "prior": self.one,
            "end": 7000,
        }

    def offer(self, **kw):
        return self.stream.observe(**(self.event | kw))

    def test_rejected_does_not_mark_seen(self):
        self.assertEqual(self.offer(http=503), "rejected")
        self.assertEqual(self.offer(), "new")
        self.assertEqual(self.offer(at=4100), "duplicate")
        self.assertEqual(self.offer(current=self.one, prior=None, end=5200), "older")

    def test_expiry_blocks_old_revisions(self):
        self.assertEqual(self.offer(at=7000), "expired")
        self.assertEqual(self.offer(at=7001), "duplicate")
        self.assertEqual(
            self.offer(current=self.one, prior=None, at=7002, end=5200), "older"
        )

    def test_conflict_closes_stream(self):
        self.assertEqual(self.offer(), "new")
        self.two[2] -= 1
        with self.assertRaises(ValueError):
            self.offer()
        self.two[2] += 1
        with self.assertRaises(ValueError):
            self.offer()

    def test_change_in_previous_packet(self):
        self.offer()
        self.one[2] -= 1
        with self.assertRaises(ValueError):
            self.offer(current=self.one, prior=None, end=5200)

    def test_invalid_rows(self):
        for edits in (
            {"http": True},
            {"at": 2900},
            {"prior": None},
            {"prior": [True, 100, 1, 1]},
            {"current": [2, 3000, 100000, True]},
            {"prior": [1, 3000, 105000, 1]},
            {"end": 3000},
            {"current": [4, 3000, 100000, 1]},
        ):
            with self.subTest(edits=edits), self.assertRaises(ValueError):
                self.offer(**edits)

    def test_non_adjacent_then_adjacent(self):
        self.offer()
        third = [3, 3500, 101000, 1]
        fourth = [4, 3800, 104000, 1]
        self.assertEqual(self.offer(current=fourth, prior=third, at=3900), "new")
        self.assertEqual(
            self.offer(current=[5, 4100, 100000, 1], prior=fourth, at=4200), "new"
        )

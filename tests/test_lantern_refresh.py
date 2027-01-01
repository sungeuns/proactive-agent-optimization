"""Validate three separate interventions and the offline result viewer."""

import copy
import io
import unittest
import zipfile
from unittest.mock import patch

from optional import lantern_queue as q
from optional import lantern_reason as h
from optional import lantern_refresh as r
from tools import lantern_refresh_page as page
from tools import roster_kit as kit
from tools.sale_times import Invalid


class RefreshTrial(unittest.TestCase):
    def test_sources(self):
        for m in (q, h, r):
            with (
                self.subTest(module=m.__name__),
                patch.object(m, "PIN", "wrong"),
                self.assertRaises(Invalid),
            ):
                m.load()
        with patch.object(r, "WORDS_PIN", "wrong"), self.assertRaises(Invalid):
            r.inputs()

    def test_text_scope(self):
        words, mapper = r.inputs()
        self.assertEqual(len(mapper), 16)
        for group in words:
            for state, text in group.items():
                markup = "<main>" + r.MARK + text + "</aside></main>"
                self.assertEqual(mapper[r.extract(markup)], state)
                for bad in (
                    markup * 2,
                    markup.replace(r.LABEL, "OTHER"),
                    text,
                    markup.replace("쿠폰", "<span hidden>쿠폰</span>"),
                    markup.replace("</aside>", ""),
                ):
                    with self.assertRaises(Invalid):
                        r.extract(bad)

    def test_outcomes(self):
        data = r.load()
        scores = r.check(data)
        for key, values in [
            ("hit", [12, 12, 15, 16, 16, 16, 20]),
            ("wrong", [0, 4, 0, 0, 0, 0, 0]),
            ("carts", [12, 20, 21, 24, 24, 24, 28]),
        ]:
            self.assertEqual([scores[k][key] for k in r.MODES], values)
        for row in data["trials"]:
            a, b = row["slots"]
            if row["event"] == "release":
                self.assertEqual(set(a["shown"]), {"prior"})
                self.assertIn("structured", b["shown"])
            if row["event"] == "fall":
                self.assertEqual(a["carts"], ["revisit"])
                self.assertEqual(a["selected"], [])
            if row["event"] == "spent":
                self.assertEqual(r.allowed(row), [False, False])
                self.assertFalse(a["shown"] or b["shown"])

    def mutations(self, module, examples):
        data = module.load()
        for path, value in examples:
            obj = trial = copy.deepcopy(data)
            for key in path[:-1]:
                obj = obj[key]
            obj[path[-1]] = value
            with (
                self.subTest(module=module.__name__, path=path),
                self.assertRaises(Invalid),
            ):
                module.check(trial)

    def test_reject_changed_observations(self):
        first = ["trials", 0, "slots", 0]
        self.mutations(
            r,
            [
                (["trials", 1, "style"], 0.0),
                (["orders"], 1),
                (first + ["visible", "revisit"], 499),
                (first + ["shown", "rule", 1], 94201),
                (first + ["before", "model"], "fake"),
                (first + ["after", "structured"], "many"),
                (first + ["reference", 0], 0),
                (first + ["count", "held"], 1),
                (first + ["matched", "prior"], "later"),
                (first + ["ready"], 1),
                (first + ["clearedMs"], 7000),
                (["trials", 2, "slots", 0, "extra"], None),
                (["trials", 1, "slots", 1, "selected"], []),
            ],
        )

    def test_queue(self):
        log = q.load()
        stats = q.check(log)
        self.assertEqual([stats[k]["hit"] for k in q.MODES], [3, 4, 4, 4, 4])
        self.assertEqual([stats[k]["wrong"] for k in q.MODES], [6, 8, 8, 8, 4])
        self.assertEqual(stats["revisit"]["extra"], 12)
        for item in log["trials"]:
            if item["event"] == "cancel":
                self.assertIsNone(item["extra"])
                self.assertFalse(item["shown"])
            if item["event"] == "after":
                self.assertIn("revisit", item["shown"])
                self.assertEqual(item["count"]["held"], 0)

    def test_reject_changed_queue(self):
        self.mutations(
            q,
            [
                (["trials", 3, "active"], True),
                (["trials", 3, "extra"], "matched"),
                (["trials", 2, "extra"], "matched"),
                (["trials", 1, "queued"], ["model"]),
                (["trials", 4, "shown"], {}),
                (["trials", 0, "delayMs"], 349),
                (["trials", 0, "reference"], None),
                (["trials", 0, "visible", "revisit"], 499),
                (["trials", 0, "count", "held"], 0),
            ],
        )

    def test_reason_filter_cost(self):
        data = h.load()
        scores = h.check(data)
        self.assertEqual([scores[k]["hit"] for k in h.MODES], [4, 4, 3, 2])
        self.assertEqual([scores[k]["wrong"] for k in h.MODES], [4, 3, 2, 2])
        self.assertEqual([scores[k]["carts"] for k in h.MODES], [8, 8, 8, 4])
        self.assertEqual([c["held"] for c in data["control"]], [None] * 4 + [False])

    def test_reject_changed_reason(self):
        self.mutations(
            h,
            [
                (["control", 0, "held"], True),
                (["trials", 2, "read", 0, "held"], False),
                (["trials", 2, "read", 2, "pass"], True),
                (["trials", 6, "reference"], [10000, 0, 94200]),
                (["trials", 6, "count", "used"], 1),
                (["trials", 7, "carts"], []),
                (["trials", 4, "visible", "fresh"], 1),
            ],
        )

    def test_public_kit(self):
        with zipfile.ZipFile(io.BytesIO(kit.package())) as z:
            prefix = kit.NAME + "/"
            self.assertEqual(z.read(prefix + "docs/refresh.ko.html"), page.render())
            for k in (
                "examples/lantern/banners.json",
                "tools/lantern_refresh.cjs",
                "tools/lantern_reason.cjs",
                "examples/lantern/reason.php",
            ):
                self.assertEqual(z.read(prefix + k), (r.d.ROOT / k).read_bytes())
            self.assertNotIn(b"save10", page.render())
            self.assertFalse(
                any(".sqlite" in n or "results/" in n for n in z.namelist())
            )

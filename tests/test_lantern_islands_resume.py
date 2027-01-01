"""Challenge the recorded coupon graph, actual guest checks and one-shot reopens."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_islands_resume as replay


def body(step):
    (request,) = step["reads"]
    return replay.r.content(request)


class ResumeEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = replay.load()
        cls.rows = cls.doc["rows"]
        cls.page = replay.d.b.Page(**cls.doc["page"])
        cls.ids = cls.doc["setup"]["ids"]
        cls.bg = cls.doc["background"]

    def test_same_approval_and_http_accounting(self):
        self.assertEqual(replay.check(self.doc), [15, 14])
        self.assertEqual((self.doc["requests"], self.doc["orders"]), (31, 0))
        self.assertEqual(
            (self.doc["approved"]["page"], self.page.page, self.page.slug),
            (462, 463, "ow-copy"),
        )
        self.assertEqual([row["idx"] for row in self.rows], [1, 60])
        for row in self.rows:
            self.assertEqual(row["build"]["rows"], 592)
            self.assertEqual(row["delay"]["end"] - row["repair"]["end"], 60)
            self.assertEqual(row["reference"]["http"], [200, 201, 400])
            self.assertEqual(row["truth"]["total"], 94200)
            self.assertEqual(body(row["lost"]), replay.r.MARKER)
            self.assertEqual(row["lost"]["status"], "retry")

    def test_expected_coverage_before_during_after(self):
        for idx, row in enumerate(self.rows):
            first = replay.d.parse(body(row["first"]))
            full = replay.d.parse(body(row["existing"]))
            partial = body(row["during"][0])
            self.assertTrue(partial.startswith(replay.agent.WARNING))
            survivor = replay.d.parse(partial.removeprefix(replay.agent.WARNING))
            self.assertEqual((first.validate(), full.validate()), (448, 449))
            self.assertEqual(
                (len(survivor.offers), survivor.validate()), (142, 427 + idx)
            )
            self.assertEqual(body(row["existing"]), body(row["after"][1]))
            self.assertEqual(len({body(a) for a in row["during"]}), 1)
            self.assertNotIn(first.offers[0].code, partial)
            offer = first.offers[row["idx"]]
            self.assertEqual(offer.code in partial, idx == 1)
            self.assertNotIn("BEAM-17", body(row["first"]))
            self.assertIn("BEAM-17", body(row["existing"]))
            self.assertEqual("BEAM-17" in partial, idx == 1)

    def test_reopened_state_and_duplicate_suppression(self):
        expected = [
            ["refused", "no_candidate", "no_candidate", "ready", "existing", "spent"],
            ["refused", "ready", "existing", "spent", "existing", "spent"],
        ]
        for row, statuses in zip(self.rows, expected, strict=True):
            steps = row["during"] + row["after"]
            self.assertEqual([step["status"] for step in steps], statuses)
            self.assertIsNone(steps[0]["stored"])
            for checkpoint in (row["existing"], steps[2], steps[4]):
                self.assertEqual(checkpoint["stored"][::2], [1, "watching"])
            self.assertEqual(row["first"]["stored"][::2], [0, "watching"])
            self.assertEqual(row["lost"]["stored"][::2], [0, "watching"])
            (ready,) = [s for s in steps if s["carts"]]
            self.assertEqual(ready["info"]["coupon"], row["change"]["rows"][0]["code"])
            self.assertEqual(ready["info"]["until"], row["item"]["start"] + 60000)
            self.assertEqual(ready["stored"][::2], [0, "spent"])
            for step in steps:
                if step["status"] == "spent":
                    self.assertEqual(step["stored"], ready["stored"])
                    self.assertEqual(step["reads"], [])
                    self.assertEqual(step["carts"], [])

    def test_sources_pages_scope_and_totals(self):
        with patch.object(replay, "PIN", "0" * 64), self.assertRaises(RuntimeError):
            replay.load()
        sources = self.doc["sources"].copy()
        self.assertIn(replay.exp.PHP, sources)
        sources[replay.exp.PHP] = "0" * 64
        for change in (
            {"sources": sources},
            {"writer": "islands"},
            {"orders": 1},
            {"page": {**self.doc["page"], "slug": "ow-return"}},
            {"approved": {**self.doc["approved"], "page": 463}},
            {"approved": {**self.doc["approved"], "until": 1}},
            {"requests": 30},
            {"requests": 31.0},
            {"rows": list(reversed(self.rows))},
        ):
            with (
                self.subTest(change=next(iter(change))),
                self.assertRaises((RuntimeError, ValueError)),
            ):
                replay.check({**self.doc, **change})

    def reject(self, index, edits):
        for path, value in edits:
            with self.subTest(index=index, path=path):
                row = deepcopy(self.rows[index])
                target = row
                for part in path[:-1]:
                    target = target[part]
                current = target[path[-1]]
                self.assertNotEqual((type(current), current), (type(value), value))
                target[path[-1]] = value
                with self.assertRaises((ValueError, RuntimeError)):
                    replay.trial(
                        row,
                        replay.exp.CASES[index],
                        self.ids,
                        self.bg,
                        self.page,
                        self.doc["build"]["finish"],
                    )

    def test_wrong_membership_index_and_expiry(self):
        row = self.rows[0]
        full = body(row["existing"])
        partial = body(row["during"][0])
        self.reject(
            0,
            [
                (("idx",), True),
                (("item", "data", "sku"), "TEA-1"),
                (("change", "rows", 0, "members"), [self.ids[220]]),
                (("reset", "rows", 0, "members"), [self.ids[60]]),
                (("change", "rows", 0, "code"), self.bg["rows"][0]["code"]),
                (("clear", "action"), "install"),
                (("build", "rows"), 591),
                (("lost", "reads", 0, "data", "content", "rendered"), full),
                (("delay", "delta"), 59),
                (("delay", "end"), row["delay"]["end"] + 1),
                (("repair", "delta"), 60),
                (("repair", "end"), row["delay"]["end"]),
                (("first", "reads", 0, "data", "content", "rendered"), full),
                (("existing", "reads", 0, "data", "content", "rendered"), partial),
                (
                    ("during", 0, "reads", 0, "data", "content", "rendered"),
                    partial.removeprefix(replay.agent.WARNING),
                ),
                (("during", 1, "reads", 0, "data", "content", "rendered"), full),
                (("after", 1, "reads", 0, "data", "content", "rendered"), partial),
            ],
        )

    def test_wrong_time_cart_or_unbound_read(self):
        row = self.rows[1]
        ready = row["during"][1]
        self.reject(
            1,
            [
                (("reference", "total"), 94200),
                (("truth", "http"), [200, 201, 400]),
                (("first", "reads", 0, "cache"), None),
                (("lost", "reads", 0, "path"), "/wp/v2/pages/462"),
                (("during", 1, "reads", 0, "wire"), True),
                (("during", 1, "reads", 0, "start"), row["first"]["start"]),
                (("during", 1, "carts", 0, "start"), ready["reads"][0]["finish"] - 1),
                (("during", 1, "carts", 0, "total"), 94201),
                (("during", 1, "carts", 0, "http"), [200, 201, 400]),
                (("during", 1, "carts"), []),
                (("during", 1, "info", "until"), ready["info"]["until"] + 1),
                (("during", 1, "info", "coupon"), self.bg["rows"][0]["code"]),
                (("during", 1, "info", "krw"), 94200.0),
                (("during", 1, "stored", 1), ready["carts"][0]["finish"] - 1),
                (("after", 0, "finish"), row["item"]["start"] + 60000),
            ],
        )

    def test_no_reenrollment_or_repeated_cart(self):
        ready = self.rows[0]["after"][0]
        self.reject(
            0,
            [
                (("first", "stored", 0), 1),
                (("existing", "stored", 0), 0),
                (("lost", "stored", 2), "spent"),
                (("lost", "status"), "no_candidate"),
                (("during", 0, "stored"), [0, 0, "watching"]),
                (("during", 1, "carts"), ready["carts"]),
                (("during", 2, "stored", 0), 0),
                (("after", 0, "stored", 2), "watching"),
                (("after", 1, "status"), "ready"),
                (("after", 2, "stored", 1), ready["stored"][1] + 1),
                (("after", 2, "reads"), ready["reads"]),
            ],
        )
        self.reject(
            1,
            [
                (("during", 2, "stored", 0), True),
                (("after", 0, "carts"), ready["carts"]),
                (("after", 2, "info"), ready["info"]),
            ],
        )


if __name__ == "__main__":
    unittest.main()

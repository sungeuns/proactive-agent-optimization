"""Challenge real multi-watch reads and the matched static and partial controls."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_islands_many as replay

exp = replay.exp
content = exp.r.content


class ManyEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = replay.load()
        cls.rows = cls.doc["rows"]
        cls.ids = cls.doc["setup"]["ids"]
        cls.paths = tuple(replay.d.b.Page(**p) for p in cls.doc["pages"])
        cls.bg = cls.doc["background"]
        cls.offer = cls.bg["rows"][30]

    def test_request_ledger_and_observed_costs(self):
        scores = replay.check(self.doc)
        self.assertEqual((self.doc["requests"], self.doc["orders"]), (93, 0))
        self.assertEqual([row["n"] for row in self.rows], [20, 20, 100, 20])
        self.assertEqual(list(scores[0]), ["each", "old", "bulk", "static"])
        self.assertEqual(list(scores[1]), list(reversed(scores[0])))
        self.assertEqual(list(scores[2]), ["old", "bulk", "static"])
        self.assertEqual(list(scores[3]), ["partial"])
        # Warmup, four interest reads, twelve registrations and one legacy stop.
        count = 2 + 4 + 12 + 1
        for row, series in zip(self.rows, scores, strict=True):
            for name, stats in series.items():
                arm = row["arms"][name]
                reads = arm["reads"]
                (bill,) = arm["carts"]
                self.assertEqual(stats["requests"], 22 if name == "each" else 3)
                count += len(reads) + 2
                self.assertEqual(stats["public_wire"], sum(l["wire"] for l in reads))
                self.assertEqual(stats["public_cpu"], sum(l["cpu"] for l in reads))
                self.assertEqual(stats["wire"], stats["public_wire"] + bill["wire"])
                self.assertEqual(stats["elapsed"], arm["finish"] - arm["start"])
        self.assertEqual(count, self.doc["requests"])
        for field, expected in (
            ("elapsed", [28273, 1896, 1025, 582]),
            ("wire", [218390, 20065, 20060, 19970]),
        ):
            self.assertEqual(
                [sum(row[k][field] for row in scores[:2]) for k in scores[0]], expected
            )
        # At 100 watches a shorter HTTP read did not give a faster handoff.
        self.assertEqual(
            [scores[2][k]["elapsed"] for k in scores[2]], [1454, 1774, 856]
        )
        self.assertLess(scores[2]["bulk"]["public_us"], scores[2]["old"]["public_us"])

    def test_exactly_one_new_item_and_handoff_per_arm(self):
        for row in self.rows:
            old = content(row["enroll"]["bulk"])
            self.assertEqual(content(row["enroll"]["old"]), old)
            self.assertEqual(content(row["enroll"]["static"]), old + "\n")
            self.assertEqual(replay.d.parse(old).validate(), 448)
            self.assertNotIn("BEAM-17", old)
            self.assertEqual(
                row["current"]["rows"][0]["members"], [self.ids[30], self.ids[220]]
            )
            for name, arm in row["arms"].items():
                self.assertEqual(
                    arm["outcomes"][:-1], [["existing", None]] * (row["n"] - 1)
                )
                result, info = arm["outcomes"][-1]
                self.assertEqual(result, "ready")
                self.assertEqual(
                    info,
                    {
                        "sku": "BEAM-17",
                        "coupon": self.offer["code"],
                        "krw": 94200,
                        "until": row["initial"]["start"] + 60000,
                    },
                )
                self.assertEqual(arm["repeat"], [["spent", None]])
                (cart,) = arm["carts"]
                self.assertEqual(
                    (cart["total"], cart["http"]), (94200, [200, 201, 200])
                )
                if name != "partial":
                    self.assertEqual(
                        replay.d.parse(content(arm["reads"][0])).validate(), 449
                    )

    def test_partial_component_without_positional_assumptions(self):
        row = self.rows[-1]
        self.assertEqual(content(row["stop"]), exp.r.MARKER)
        (read,) = row["arms"]["partial"]["reads"]
        raw = content(read)
        self.assertTrue(raw.startswith(exp.agent.WARNING))
        offers = replay.d.parse(raw.removeprefix(exp.agent.WARNING)).offers
        self.assertEqual(len(offers), 142)
        visible = {entry.code for entry in offers}
        self.assertIn(self.offer["code"], visible)
        self.assertNotIn(self.bg["rows"][0]["code"], visible)
        products = {pid for o in offers for pid, _ in o.items}
        hidden = [offer for offer in self.bg["rows"] if offer["code"] not in visible]
        self.assertEqual(len(hidden), 8)
        for offer in hidden:
            self.assertTrue(products.isdisjoint(offer["members"]))

    def test_archived_bindings(self):
        with patch.object(replay, "PIN", "0" * 64), self.assertRaises(RuntimeError):
            replay.load()
        sources = self.doc["sources"].copy()
        for name in (
            exp.PLAN,
            "tools/lantern_islands_many.py",
            "optional/lantern_islands_many_run.py",
        ):
            self.assertIn(name, sources)
        sources[exp.PLAN] = "0" * 64
        pages = deepcopy(self.doc["pages"])
        pages[1]["slug"] = "ow-copy"
        for replacement in (
            {"writer": "islands"},
            {"orders": 1},
            {"pages": pages},
            {"sources": sources},
            {"approved": {**self.doc["approved"], "page": self.paths[0].page}},
            {"build": {**self.doc["build"], "rows": 593}},
            {"requests": 92},
        ):
            with (
                self.subTest(field=next(iter(replacement))),
                self.assertRaises(RuntimeError),
            ):
                replay.check({**self.doc, **replacement})

    def reject(self, original, edits, verify):
        for path, value in edits:
            with self.subTest(path=path):
                edited = deepcopy(original)
                node = edited
                for k in path[:-1]:
                    node = node[k]
                old = node[path[-1]]
                self.assertNotEqual((type(old), old), (type(value), value))
                node[path[-1]] = value
                with self.assertRaises((ValueError, RuntimeError)):
                    verify(edited)

    def reject_arm(self, index, name, edits):
        row = self.rows[index]
        original = row["arms"][name]
        watches = exp.g.watches(self.ids, row["initial"], row["n"])
        page = exp.page_for(self.paths, name)
        html = content(original["reads"][0])

        def verify(log):
            return replay.arm(
                log, name, watches, page, self.offer, html, original["start"]
            )

        verify(original)
        self.reject(original, edits, verify)

    def reject_trial(self, index, edits):
        def verify(row):
            return replay.trial(
                row,
                exp.CASES[index],
                self.ids,
                self.paths,
                self.bg,
                {r["code"] for r in self.bg["rows"]},
                self.doc["build"]["finish"],
            )

        verify(self.rows[index])
        self.reject(self.rows[index], edits, verify)

    def test_arm_rejects_cart_and_subject_substitution(self):
        arm = self.rows[0]["arms"]["bulk"]
        bill = arm["carts"][0]
        self.reject_arm(
            0,
            "bulk",
            [
                (("carts",), []),
                (("carts",), [bill, bill]),
                (("carts", 0, "http"), [200, 201, 400]),
                (("carts", 0, "total"), 104200),
                (("carts", 0, "wire"), 0),
                (("carts", 0, "start"), arm["reads"][0]["finish"] - 1),
                (("outcomes", 0, 0), "ready"),
                (("outcomes", 19, 1, "sku"), "TEA-1"),
                (("outcomes", 19, 1, "coupon"), self.bg["rows"][0]["code"]),
                (("outcomes", 19, 1, "until"), self.offer["end"] * 1000),
                (("outcomes", 19, 1, "krw"), 104200),
                (("repeat", 0, 0), "ready"),
            ],
        )

    def test_arm_rejects_late_or_wrong_page(self):
        arm = self.rows[2]["arms"]["bulk"]
        self.reject_arm(
            2,
            "bulk",
            [
                (("start",), float(arm["start"])),
                (("closed",), arm["finish"] - 1),
                (("finish",), arm["carts"][0]["finish"] - 1),
                (("reads",), arm["reads"] * 2),
                (("reads", 0, "cache"), None),
                (("reads", 0, "path"), self.paths[1].path()),
                (("reads", 0, "data", "content", "protected"), True),
                (("reads", 0, "data", "content", "rendered"), exp.r.MARKER),
                (("reads", 0, "cpu"), True),
                (("reads", 0, "us"), 0),
            ],
        )
        delayed = {**arm, "finish": arm["start"] + 5001, "closed": arm["start"] + 5001}
        row = self.rows[2]
        with self.assertRaisesRegex(RuntimeError, "budget"):
            replay.arm(
                delayed,
                "bulk",
                exp.g.watches(self.ids, row["initial"], 100),
                self.paths[2],
                self.offer,
                content(arm["reads"][0]),
                arm["start"],
            )
        individual = self.rows[0]["arms"]["each"]
        self.reject_arm(
            0,
            "each",
            [
                (("reads",), individual["reads"][:-1]),
                (("reads", 19, "start"), individual["reads"][0]["start"]),
            ],
        )

    def test_trial_rejects_wrong_arms_enrollment_or_coupon(self):
        row = self.rows[0]
        self.reject_trial(
            0,
            [
                (("order",), list(reversed(row["order"]))),
                (("arms",), {"bulk": row["arms"]["bulk"]}),
                (("n",), 100),
                (("initial", "data", "id"), self.ids[0]),
                (("stage", "page"), self.paths[2].page),
                (
                    ("enroll", "old", "data", "content", "rendered"),
                    content(row["arms"]["old"]["reads"][0]),
                ),
                (("enroll", "bulk", "path"), self.paths[1].path()),
                (("enroll", "static", "n"), 2),
                (("current", "rows", 0, "members"), [self.ids[30]]),
                (("current", "rows", 0, "end"), self.offer["end"] + 1),
                (("current", "rows", 0, "code"), self.bg["rows"][0]["code"]),
                (("saved", "page"), self.paths[1].page),
                (("fault",), self.rows[-1]["fault"]),
                (("reset", "rows", 0, "members"), [self.ids[220]]),
            ],
        )

    def test_trial_rejects_silent_partial_return(self):
        part = self.rows[-1]
        html = content(part["arms"]["partial"]["reads"][0])
        self.reject_trial(
            -1,
            [
                (("fault", "case"), "private"),
                (("stop", "data", "content", "rendered"), html),
                (("repair", "case"), "visible"),
                (("saved",), self.rows[0]["saved"]),
                (
                    ("arms", "partial", "reads", 0, "data", "content", "rendered"),
                    html.removeprefix(exp.agent.WARNING),
                ),
                (
                    ("arms", "partial", "reads", 0, "data", "content", "rendered"),
                    content(self.rows[0]["arms"]["bulk"]["reads"][0]),
                ),
            ],
        )


if __name__ == "__main__":
    unittest.main()

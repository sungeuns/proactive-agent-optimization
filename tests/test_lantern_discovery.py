import copy
import io
import json
import unittest
import zipfile
from collections import Counter
from unittest.mock import patch

from optional import lantern_binding as b
from optional import lantern_discovery as d
from optional import lantern_scope as s
from tools import lantern_page, roster_kit
from tools.sale_times import Invalid


class Discovery(unittest.TestCase):
    def test_inputs(self):
        cards, data = d.corpus()
        self.assertEqual(len(data), 48)
        self.assertEqual(len({r["text"] for r in data + s.rows()}), 72)
        self.assertEqual(len(list(d.plan(cards, data))), 384)
        self.assertEqual(len(list(s.plan())), 192)
        self.assertEqual(set(s.audit().values()), {"other", "end", "unsure"})
        for arm in d.ARMS:
            batch = d.batch(arm, "reverse")
            for r in batch["requests"]:
                self.assertEqual(set(r), {"n", "locale", "query"})
                self.assertEqual(r["query"], data[r["n"] - 1]["text"])
            for lang, opts in batch["available"].items():
                self.assertEqual(list(opts), list("ABCD"))
                self.assertEqual(
                    opts["C"], d.listed(cards, lang, arm, "reverse")["timing"]
                )
                self.assertEqual("get_coupon_timing" in opts["C"], arm != "opaque")

    def test_slot_is_not_identity(self):
        t = d.classify("B" * 384)
        for arm in d.ARMS:
            self.assertEqual(t["K01"][arm], {"normal": "timing", "reverse": "reminder"})
        with self.assertRaises(ValueError):
            d.classify("N" * 383)
        self.assertEqual(d.terms("상점 쿠폰 ＡＢＣ"), {"상점", "쿠폰", "abc"})

    def test_discovery(self):
        t = d.load("main")
        r = d.report(t)
        for k, expected in {
            "twice": [5, 8, 10, 10],
            "correct": [73, 82, 82, 78],
            "changed": [10, 8, 8, 9],
            "bad": [0, 0, 0, 2],
            "both_top2": [3, 4, 16, 16],
        }.items():
            self.assertEqual([r[arm][k] for arm in d.ARMS], expected)
        self.assertEqual(
            [d.report(t, l)["localized"]["twice"] for l in d.LANG.values()], [2, 4, 4]
        )
        self.assertEqual(d.read(d.SMALL)["outputs"].count("N"), 383)
        scores = d.report(d.load("panel"))
        self.assertEqual([scores[k]["twice"] for k in d.ARMS], [8, 16, 16, 16])

    def test_prevent_substitution(self):
        for key in ("main", "small", "panel"):
            with (
                patch.object(d, "sha", return_value="unknown"),
                self.assertRaises(Invalid),
            ):
                d.load(key)
        with patch.object(s, "AUDIT_PIN", "bad"), self.assertRaises(Invalid):
            s.audit()
        with patch.object(s, "INPUT", "bad"), self.assertRaises(Invalid):
            s.rows()
        with patch.object(b, "PIN", "bad"), self.assertRaises(Invalid):
            b.load()
        for key in (
            "sources",
            "build",
            "model",
            "weight",
            "archive",
            "requests",
            "outputs",
        ):
            for file, method, arg in [
                (d.OUT, d.model_choices, False),
                (s.path("main"), s.classify, "main"),
            ]:
                trace = d.read(file)
                trace[key] = "?" if key != "outputs" else ["?"] * len(trace[key])
                with self.subTest(file=file, key=key), self.assertRaises(Invalid):
                    method(trace, arg)

    def test_scope_mapping(self):
        trace = d.read(s.path("main"))
        for index in [0, 95, 96, 191]:
            trace2 = copy.deepcopy(trace)
            trace2["outputs"][index] = "get_coupon_timing" if index < 96 else "B"
            with self.assertRaises(Invalid):
                s.classify(trace2, "main")
        scores = s.report(s.load("main"))
        self.assertEqual([scores[k]["twice"] for k in s.ARMS], [2, 2, 7, 0])
        self.assertEqual([scores[k]["bad"] for k in s.ARMS], [7, 8, 9, 2])
        self.assertEqual(
            [scores["names"][k] for k in ("personal", "uncertain", "other")], [4, 4, 1]
        )
        self.assertEqual(
            sum(v["none"] for v in s.report(s.load("small")).values()), 189
        )

    def test_mixed_intents(self):
        p = b.proposals()
        self.assertEqual(Counter(p["localized_both"]), {"unsure": 5, "end": 5})
        self.assertEqual(
            Counter(p["ko_names_both"]),
            {"end": 3, "global": 4, "personal": 3, "unsure": 3, "other": 1},
        )
        self.assertEqual(
            Counter(p["ko_names_either"]),
            {"end": 4, "global": 4, "personal": 4, "unsure": 4, "other": 1},
        )

    def test_restore(self):
        data = b.load()
        for i, r in enumerate(data):
            scores = b.check(r, reverse=bool(i))
            self.assertEqual(scores["now"], 10)
            self.assertEqual(scores["later"], 90)
            self.assertEqual(scores["blocked"], 15)
            self.assertEqual(scores["change"]["states"], ["now", "later"])
            self.assertEqual(
                [scores[k]["reads"] for k in ("separate", "ten", "shared")],
                [100, 10, 1],
            )
            self.assertNotRegex(json.dumps(r["result"]), r"[a-f0-9]{32}")
            for gate in r["result"]["gate"].values():
                self.assertFalse(
                    any(
                        gate[k]
                        for k in ("personal", "unsure", "other", "withoutApproval")
                    )
                )
            with self.assertRaises(Invalid):
                b.check(r, reverse=not i)

    def test_invalid_restore(self):
        original = b.load()[0]
        for fields, value in [
            (["gate", "ko_names_both", "personal"], 1),
            (["gate", "ko_names_both", "withoutApproval"], False),
            (["gate", "localized_both", "confirmedEnd"], 10),
            (["separate", "states", 0], "later"),
            (["shared", "states", 99], "hold"),
            (["shared", "reads"], True),
            (["ten", "reads"], 1),
            (["shared", "ttlMax"], 11),
            (["separate", "minLeft"], 0),
            (["change", "left"], 0),
            (["change", "last"], [True, True]),
            (["change", "states"], ["now", "now"]),
            (["denied"], []),
            (["protocol"], "old"),
            (["extra"], 1),
        ]:
            changed = copy.deepcopy(original)
            obj = changed["result"]
            for k in fields[:-1]:
                obj = obj[k]
            obj[fields[-1]] = value
            with self.subTest(fields=fields), self.assertRaises(Invalid):
                b.check(changed)

    def test_kit(self):
        with zipfile.ZipFile(io.BytesIO(roster_kit.package())) as z:
            base = roster_kit.NAME + "/"
            self.assertEqual(
                z.read(base + "docs/lantern.ko.html"), lantern_page.render()
            )
            for k in (
                "examples/lantern/contract.json",
                "examples/lantern/resume.cjs",
                "tests/lantern-binding.test.cjs",
                "pilot/lantern-discovery.ko.md",
            ):
                self.assertEqual(z.read(base + k), (d.ROOT / k).read_bytes())

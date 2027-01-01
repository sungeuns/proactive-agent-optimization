"""Independent checks of workload accounting on immutable synthetic observations."""

import copy
import hashlib
import json
import random
import unittest

from optional.woo import workload as lab


class Workload(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(lab.REPORT.read_bytes())
        cls.analysis = cls.data["analysis"]

    def test_equal_inputs_and_total_costs(self):
        self.assertEqual(self.data["orders"], 0)
        self.assertEqual(self.data["versions"]["woocommerce"], "11.4.1")
        self.assertEqual(self.data["versions"]["wordpress"], "7.2")
        rng = random.Random(1414)
        original = json.loads(lab.SIGNAL.read_bytes())["trials"]
        for trial, before in zip(self.data["trials"], original, strict=True):
            self.assertEqual(trial["amount"], before["amount"])
            self.assertEqual(
                trial["prime"]["quote"], trial["warmup"]["resume"]["quote"]
            )
            self.assertEqual(len(trial["samples"]), 28)
            for s, ref in zip(trial["samples"], before["samples"], strict=True):
                self.assertEqual(s["order"], rng.sample(lab.OPS, len(lab.OPS)))
                self.assertEqual(s["step"], ref["step"])
                rows = s["rows"]
                items = before["catalogs"][ref["catalog"]]
                fingerprint = hashlib.sha256(
                    json.dumps(items, separators=(",", ":")).encode()
                ).hexdigest()
                for key in ("attached", "price"):
                    self.assertEqual(rows[key]["rows_sha256"], fingerprint)
                for key in ("terms", "attached", "single_attached"):
                    terms = rows[key]["terms"]
                    self.assertEqual(terms, ref["settings"])
                    self.assertEqual(
                        rows[key]["terms_bytes"],
                        len(json.dumps(terms, separators=(",", ":")).encode()),
                    )
                    self.assertGreater(rows[key]["terms_ns"], 0)
                    self.assertLessEqual(rows[key]["terms_sql"], rows[key]["body_sql"])
                for key in ("fresh", "resume"):
                    self.assertEqual(
                        rows[key]["quote"],
                        {k: ref["oracle"][k] for k in ("shipping", "total")},
                    )
                for name, row in rows.items():
                    expected = {
                        "price": 2,
                        "terms": 0,
                        "attached": 2,
                        "single_attached": 1,
                        "fresh": 5,
                        "resume": 1,
                    }
                    self.assertEqual(row["dispatches"], expected[name])
                    self.assertGreater(row["boot_sql"], 0)
                    self.assertGreaterEqual(
                        row["sql"], row["boot_sql"] + row["body_sql"]
                    )
                    self.assertGreater(row["cpu_us"], row["body_cpu_us"])
                    self.assertGreater(row["wall_us"], 0)
                    self.assertFalse(
                        set(row).intersection(
                            {"token", "cart_token", "nonce", "cookie", "address"}
                        )
                    )

    def test_costs_include_enrollment_retries_and_early_stop(self):
        self.assertEqual(self.analysis, lab.analyze(self.data))
        expected = {
            "direct_fresh": (0, 51, 22),
            "direct_resume": (0, 51, 22),
            "list_always": (56, 50, 22),
            "list_resume": (56, 50, 22),
            "item_only": (56, 4, None),
            "separate": (112, 6, 22),
            "attached": (56, 6, 22),
            "attached_resume": (56, 6, 22),
            "single_attached": (56, 6, 22),
            "periodic": (56, 17, 22),
            "lost_periodic": (56, 16, 24),
            "revision_lost": (56, 6, 23),
            "cart_lost": (56, 8, 23),
        }
        self.assertEqual(set(self.analysis["fixed"]), set(expected))
        for path, (reads, carts, record) in expected.items():
            fixed = self.analysis["fixed"][path]
            demand = self.analysis["on_demand"][path]
            self.assertEqual(fixed["records"], [record, None])
            self.assertEqual(fixed["public"]["calls"], reads)
            self.assertEqual(fixed["private"]["calls"], carts)
            skipped = 27 - record if record else 0
            self.assertEqual(demand["public"]["calls"], reads - skipped * (reads // 56))
            self.assertEqual(demand["private"], fixed["private"])
        direct = self.analysis["fixed"]["direct_resume"]
        self.assertEqual(direct["private"]["dispatches"], 2 * 5 + 49)
        self.assertEqual(
            self.analysis["fixed"]["attached"]["private"]["dispatches"], 30
        )

    def test_equal_public_schedule_and_no_personal_cart_sharing(self):
        fixed = self.analysis["fixed"]
        for field in lab.FIELDS:
            public = sum(
                s["rows"]["attached"][field]
                for trial in self.data["trials"]
                for s in trial["samples"]
            )
            carts = sum(
                trial["samples"][i]["rows"]["fresh"][field]
                for trial in self.data["trials"]
                for i in (0, 1, 22)
            )
            direct = sum(
                sample["rows"]["resume" if sample["step"] else "fresh"][field]
                for trial, count in zip(self.data["trials"], [23, 28], strict=True)
                for sample in trial["samples"][:count]
            )
            for readers in (1, 10, 100):
                self.assertEqual(
                    lab.scale(fixed["attached"], readers, True)[field],
                    public + readers * carts,
                )
                self.assertEqual(
                    lab.scale(fixed["attached"], readers, False)[field],
                    readers * (public + carts),
                )
                for shared in (True, False):
                    self.assertEqual(
                        lab.scale(fixed["direct_resume"], readers, shared)[field],
                        readers * direct,
                    )
        with self.assertRaises(ValueError):
            lab.scale(fixed["attached"], 0, True)

    def test_reject_stale_cart_or_incomplete_row(self):
        altered = copy.deepcopy(self.data)
        sample = altered["trials"][0]["samples"][22]["rows"]
        previous = altered["trials"][0]["samples"][21]["rows"]
        for op in ("attached", "resume", "fresh", "terms", "single_attached"):
            original = sample[op]
            sample[op] = previous[op]
            with self.assertRaises(RuntimeError):
                lab.analyze(altered)
            sample[op] = original
        sample["price"]["rows_sha256"] = ""
        with self.assertRaises(RuntimeError):
            lab.analyze(altered)

"""Check independent sales terms and degraded messages without reading mail."""

import json
import subprocess
import sys
import unittest
from itertools import product

from optional import inbox_reader as mail
from optional import surprise_reader as study


class SurpriseReader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(study.REPORT.read_bytes())

    def test_fixture_replay(self):
        self.assertEqual(study.REPORT.read_bytes(), mail.canonical(study.run()))
        self.assertEqual(self.data["encoded"], self.data["decoded"])
        rows = self.data["decoded"]
        self.assertEqual(len(rows), 84)
        self.assertEqual(
            {(r["mode"], r["cte"], r["item"]) for r in rows},
            set(product(study.MODES, study.CTES, range(3))),
        )
        self.assertEqual(self.data["limit"], 20000)
        self.assertEqual(self.data["gogcli"], "github.com/openclaw/gogcli@v0.52.0")
        self.assertEqual(self.data["openclaw"], "2026.12.12")

    def test_survival_and_conflicts(self):
        valid = {"first", "before_long", "plain_only"}
        spurious = {"hidden_duplicate", "html_stale"}
        clipped = {"split", "last", "hidden_duplicate", "before_long"}
        for row in self.data["decoded"]:
            mode = row["mode"]
            self.assertEqual(row["source"], mode in valid | {"split", "last"})
            self.assertEqual(row["exact"], mode in valid | spurious)
            self.assertEqual(row["clipped"], mode in clipped)
            self.assertEqual(row["length"] > 20000, mode in clipped)

    def test_truncation_filter_does_not_catch_hidden_html(self):
        rows = self.data["decoded"]
        visible = [r for r in rows if r["exact"]]
        short = [r for r in visible if not r["clipped"]]
        self.assertEqual(len(visible), 30)
        self.assertEqual(sum(r["source"] for r in visible), 18)
        self.assertEqual(len(short), 18)
        self.assertEqual(sum(r["source"] for r in short), 12)
        self.assertEqual({r["mode"] for r in short if not r["source"]}, {"html_stale"})
        self.assertEqual(
            {r["mode"] for r in visible if r["source"] and r["clipped"]},
            {"before_long"},
        )

    def test_synthetic_only(self):
        for mode, cte in product(study.MODES, study.CTES):
            msg = study.wire((mode, cte, 0))
            self.assertEqual(str(msg["To"]), "shopper@example.invalid")
            self.assertEqual(str(msg["From"]), "store@example.invalid")
            self.assertEqual(list(msg.iter_attachments()), [])
            self.assertFalse(msg.defects)
            for field in ("Cc", "Bcc", "Reply-To"):
                self.assertNotIn(field, msg)
        for forbidden in [
            b"@example",
            b"messageId",
            b"<html",
            b"Your requested update",
        ]:
            self.assertNotIn(forbidden, study.REPORT.read_bytes())

    def test_cli_and_utc_review(self):
        for i, (sku, price, end) in enumerate(study.ITEMS):
            lines = subprocess.check_output(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "tools.offer_line",
                    sku,
                    str(price),
                    end,
                    "--shipping-review",
                    study.DATES[i],
                ],
                cwd=mail.ROOT,
                text=True,
            )
            self.assertEqual(lines.splitlines(), self.data["pairs"][i])
            self.assertEqual(
                lines.splitlines()[1],
                f"SKU {sku} | Check shipping at 2031-06-0{i + 4}T18:00:00Z",
            )
            self.assertTrue(study.accepts(lines, i))
            self.assertFalse(study.accepts(lines, (i + 1) % 3))
            self.assertFalse(study.accepts(lines.replace("18:00:00Z", "18:00:01Z"), i))
            self.assertFalse(study.accepts(lines + lines.splitlines()[1], i))


if __name__ == "__main__":
    unittest.main()

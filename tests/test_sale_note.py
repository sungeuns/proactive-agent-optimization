"""Round-trip the seller's actual generated note and the archived WooCommerce extracts."""

import json
import re
import subprocess
import sys
import unittest
from collections import Counter
from datetime import datetime, timezone

from optional.slots import digest, panel
from optional.woo.note import REPORT, layouts, machine, notices
from tools.sale_note import MAXIMUM, read_hint


def tab(note):
    return f'<div id="tab-description">{note}</div>'


class Note(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(REPORT.read_bytes())
        cls.note = cls.report["example"]["paragraph"]
        cls.text = re.sub("<[^>]+>", "", cls.note)

    def test_exact_instant_and_exclusive_boundary(self):
        expected = int(datetime(2030, 6, 13, 5, 1, tzinfo=timezone.utc).timestamp())
        hint = {
            "sku": "Q",
            "kind": "timing_hint",
            "listed_krw": "700000",
            "start": expected,
            "end_exclusive": expected + 120,
        }
        self.assertEqual(read_hint(tab(self.note).encode(), "Q"), hint)
        self.assertEqual(read_hint(self.text.encode(), "Q", markdown=True), hint)
        self.assertEqual(
            machine(self.report["example"]["full"]), {"times": True, "offer": True}
        )
        for i, notice in enumerate(self.report["example"]["schedules"]):
            read = read_hint(tab(notice).encode(), "Q")
            self.assertEqual(
                (read["start"], read["end_exclusive"]),
                (expected + 60 * i, expected + 60 * i + 120),
            )

    def test_only_an_unambiguous_text_and_matching_clock(self):
        note = self.note
        for body in [
            note,
            tab(note) + tab(note),
            tab(note * 2),
            tab(note).replace("tab-description", "tab-reviews"),
            tab(note.replace("+09:00", "+08:00", 1)),
            tab(note.replace("14:01", "14:04", 1)),
            tab(note.replace("14:01", "14:04")),
            tab(note.replace("2030-06-13", "2030-02-29")),
            tab(note.replace("datetime=", "title=")),
            tab(note.replace("<p>", "<p hidden>")),
            tab(note.replace("700000", "0")),
            tab(note.replace("700000", "9" * 19)),
            tab(note.replace("Q ·", "q ·")),
            tab(note.replace("원 (KRW)", " USD")),
            tab("<aside>" + note + "</aside>"),
            tab(note).removesuffix("</div>"),
            tab("<p>" + self.text + "</p>"),
            tab(note + "<p>" + self.text + "</p>"),
            "x" * MAXIMUM + tab(note),
        ]:
            with self.subTest(fragment=body[:80]):
                self.assertIsNone(read_hint(body.encode(), "Q"))
        self.assertIsNone(read_hint(b"\xff", "Q"))
        self.assertIsNone(
            read_hint((self.text + "\n" + self.text).encode(), "Q", markdown=True)
        )
        self.assertIsNone(read_hint(self.text.encode(), "S", markdown=True))
        self.assertEqual(
            read_hint(
                (tab(note) + '<div id="tab-reviews">' + note + "</div>").encode(), "Q"
            )["sku"],
            "Q",
        )

    def test_each_visible_clock_must_be_wrapped_by_its_own_time_tag(self):
        note = self.note
        for altered in (
            note.replace(">14:01</time>", "></time>14:01"),
            note.replace(">14:03</time>", ">14:</time>03"),
            note.replace("Start <time", "<time").replace(">14:01", ">Start 14:01"),
            note.replace(">14:01</time>", "/>14:01"),
            note.replace("</time>", "", 1),
            note.replace(" · End", "<br> · End"),
            note.replace(">14:03", ">14:<img alt='59'>03"),
            note + note.replace("<p>", "<p>  "),
        ):
            with self.subTest(markup=altered):
                self.assertIsNone(read_hint(tab(altered).encode(), "Q"))

    def test_unrecognized_or_hidden_description_attributes(self):
        for attribute in (
            "hidden",
            "hidden='false'",
            'aria-hidden="true"',
            'style="display:none"',
            'id="another-tab"',
        ):
            markup = tab(self.note).replace("<div ", f"<div {attribute} ")
            with self.subTest(attribute=attribute):
                self.assertIsNone(read_hint(markup.encode(), "Q"))

    def test_cli_does_not_persist_or_print_unreadable_input(self):
        for value, code in [(tab(self.note), 0), ("private sentinel", 1)]:
            p = subprocess.run(
                [sys.executable, "-B", "-m", "tools.sale_note", "-", "--sku", "Q"],
                input=value.encode(),
                capture_output=True,
                check=False,
            )
            self.assertEqual(p.returncode, code)
            self.assertNotIn(b"private sentinel", p.stdout + p.stderr)
            self.assertEqual(json.loads(p.stdout), read_hint(value.encode(), "Q"))

    def test_placement_breakdown(self):
        report = self.report["placements"]
        self.assertEqual(report["input_sha256"], digest(list(layouts(self.note))))
        self.assertEqual(len(report["rows"]), 18)
        self.assertEqual(len(report["outcomes"]), 10)
        for name, totals in report["outcomes"].items():
            self.assertEqual(
                totals, Counter(row[name] for row in report["rows"].values())
            )
        self.assertEqual(report["outcomes"]["start"], {"11": 18})
        self.assertEqual(report["outcomes"]["end"], {"11": 18})
        self.assertEqual(report["outcomes"]["aside"], {"11": 2, "00": 15, "??": 1})
        self.assertEqual(report["outcomes"]["footer"], report["outcomes"]["aside"])

    def test_store_permissions_and_markup(self):
        self.assertEqual(self.report["woocommerce"]["wordpress"], "7.2")
        self.assertEqual(self.report["woocommerce"]["woocommerce"], "11.4.1")
        self.assertEqual(set(self.report["actors"]), {"admin", "manager"})
        for actor, run in self.report["actors"].items():
            self.assertEqual(run["unfiltered"], actor == "admin")
            self.assertEqual(run["kses"], actor == "manager")
            self.assertTrue(run["reviews"])
            for key, source in notices(self.report["example"]).items():
                row = run["items"][key]
                oracle = machine(source)
                if actor == "manager":
                    oracle["offer"] = False
                self.assertEqual(row["saved"], oracle)
                self.assertEqual(row["guest"], oracle)
                self.assertTrue(row["reviews_in_markdown"])
                self.assertFalse(any(row["note"].values()))
        self.assertTrue(
            self.report["comparison"]["items"]["paragraph"]["note"]["markdown"]
        )
        self.assertFalse(self.report["comparison"]["reviews"])

    def test_review_setting_same_description_and_clock(self):
        a = self.report["paired"]["reviews"]
        b = self.report["paired"]["without_reviews"]
        for spec, original, control in zip(panel(), a, b, strict=True):
            self.assertEqual(original["fragment"], control["fragment"])
            for row in (original, control):
                self.assertEqual(row["id"], spec["id"])
                self.assertEqual(read_hint(row["fragment"].encode(), "Q"), row["html"])
                self.assertEqual(
                    read_hint(row["note_lines"].encode(), "Q", markdown=True),
                    row["markdown"],
                )
                self.assertEqual(row["text"], row["markdown"])
                self.assertEqual(row["html"] is None, spec["kind"] == "stale")
                if row["html"]:
                    self.assertEqual(
                        row["html"]["start"],
                        int(
                            datetime(
                                2030, 6, 13, 5, spec["start"], tzinfo=timezone.utc
                            ).timestamp()
                        ),
                    )
                    self.assertEqual(
                        row["html"]["end_exclusive"] - row["html"]["start"], 120
                    )
        self.assertEqual(sum(bool(row["markdown"]) for row in a[:24]), 16)
        self.assertEqual(sum(bool(row["markdown"]) for row in b[:24]), 24)
        self.assertEqual(sum(row["reviews_in_markdown"] for row in a[:24]), 8)

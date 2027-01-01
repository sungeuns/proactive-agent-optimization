"""Reconstruct the paired inputs, independent clocks, screen scores and report."""

import copy
import json
import re
import unittest
from collections import Counter
from datetime import datetime

from optional import slot_clock, slot_probe, slot_sensitivity, slot_text, slot_wait
from optional.slot_scores import REPORT, inspect, plan, predictions, score, woo_inputs
from optional.slot_screens import decode, encode, validate
from optional.slots import (
    BROWSER,
    GRAMMAR,
    INPUT,
    PROMPT,
    SCREEN,
    clock,
    digest,
    guess,
    model_inputs,
    pages,
    panel,
    path_for,
)
from tools.slot_report import OUTPUT, generate, payload


class SlotInputs(unittest.TestCase):
    def test_balanced_panel_and_conflict_controls(self):
        cases = panel()
        self.assertEqual(
            Counter(row["kind"] for row in cases),
            {"clean": 24, "stale": 4, "late": 2, "over": 2},
        )
        self.assertEqual(
            Counter(row["start"] for row in cases[:24]), {i: 4 for i in range(1, 7)}
        )
        self.assertEqual(
            len(
                {(r["start"], r["lang"], r["twelve"], r["second"]) for r in cases[:24]}
            ),
            24,
        )
        chrome = json.loads(BROWSER.read_bytes())
        for case, source, render in zip(cases, pages(), chrome["pages"], strict=True):
            self.assertEqual(source["id"], render["id"])
            self.assertEqual(
                source["plain"],
                re.sub(
                    r'<script type="application/ld\+json">.*?</script>',
                    "",
                    source["offer"],
                ),
            )
            self.assertEqual(
                source["plain"],
                re.sub(r'<time datetime="[^"]+">', "<span>", source["time"]).replace(
                    "</time>", "</span>"
                ),
            )
            self.assertEqual(
                source["line"],
                source["aside"]
                .replace('<aside class="times">', '<p class="times">')
                .replace("</aside>", "</p>"),
            )
            self.assertNotEqual(render["pixels_sha256"], render["line_pixels_sha256"])
            self.assertRegex(render["pixels_sha256"], r"^[a-f0-9]{64}$")
            self.assertNotIn("Start ", render["visible"])
            self.assertIn("SKU Q · Start " + clock(case["start"]), render["line"])
            block = json.loads(
                source["offer"].split('application/ld+json">')[1].split("</script>")[0]
            )
            (offer,) = [obj["offers"] for obj in block["@graph"] if obj["sku"] == "Q"]
            first = datetime.fromisoformat(offer["validFrom"])
            last = datetime.fromisoformat(offer["validThrough"])
            self.assertEqual((last - first).total_seconds(), 119)
            self.assertEqual(first.strftime("%H:%M"), render["offer"])
            self.assertEqual(render["time"], render["offer"])
            self.assertEqual(
                render["offer"] == clock(case["start"]), case["kind"] != "stale"
            )

    def test_extractor_channels(self):
        inputs = model_inputs()
        study = json.loads(INPUT.read_bytes())
        self.assertEqual(study["runtime"]["openclaw"], "2026.12.12")
        for case in study["rows"]:
            values = case["extracts"]
            for arm in ("time", "offer", "aside"):
                self.assertEqual(values["plain"], values[arm])
            for mode in ("markdown", "text"):
                self.assertIn("SKU Q · Start ", values["line"][mode])
                self.assertNotIn("SKU Q · Start ", values["plain"][mode])
            self.assertEqual(inputs[case["id"]]["summary"], values["line"]["markdown"])

    def test_sensitivity_separate_from_primary(self):
        old = json.loads(path_for(slot_probe.MODEL).read_bytes())
        diagnostic = json.loads(slot_probe.REPORT.read_bytes())
        short = json.loads(slot_sensitivity.REPORT.read_bytes())
        self.assertEqual(len(old["predictions"]), 32)
        self.assertTrue(
            all(
                value == "SKIP"
                for row in old["predictions"].values()
                for value in row.values()
            )
        )
        self.assertEqual(
            diagnostic["input_sha256"],
            digest([slot_probe.questions(), slot_probe.INSTRUCTIONS, GRAMMAR]),
        )
        self.assertEqual(diagnostic["answers"]["original"]["simple"], "11:26")
        self.assertNotEqual(diagnostic["answers"]["short"]["other"], "SKIP")
        self.assertEqual(
            short["input_sha256"],
            digest([slot_sensitivity.sources(), slot_sensitivity.PROMPT, GRAMMAR]),
        )
        for name, n in (("markdown", 3), ("summary", 11)):
            self.assertEqual(
                sum(
                    short["answers"][row["id"]][name] == clock(row["start"])
                    for row in panel()[:24]
                ),
                n,
            )
        paired = json.loads(slot_clock.REPORT.read_bytes())
        altered = slot_clock.changed()
        self.assertEqual(
            paired["input_sha256"],
            digest([altered, paired["markdown"], PROMPT, GRAMMAR]),
        )
        self.assertEqual(set(paired["answers"]), set(altered))
        self.assertEqual(len(altered), 12)
        self.assertEqual(paired["build"], old["build"])
        originals = json.loads(path_for(slot_clock.MODEL).read_bytes())
        for channel, count in (("plain", 12), ("markdown", 8)):

            def correct(data, channel=channel):
                return sum(
                    data[c["id"]][channel] == clock(c["start"])
                    for c in panel()[:24]
                    if c["twelve"]
                )

            self.assertEqual(correct(originals["predictions"]), 0)
            self.assertEqual(correct(paired["answers"]), count)
        for case in panel()[:24]:
            if case["twelve"]:
                self.assertIn(clock(case["start"]), paired["markdown"][case["id"]])

    def test_known_prose_templates_as_a_strong_control(self):
        data = slot_text.run()
        self.assertEqual(json.loads(slot_text.REPORT.read_bytes()), data)
        self.assertEqual(data["clean"], {"visible": 24, "markdown": 24})
        sample = model_inputs()["S07"]["markdown"]
        self.assertEqual(slot_text.opening(sample), "14:04")
        for bad in (
            sample.replace("SKU Q", "SKU S"),
            sample + "\n" + sample,
            sample.replace("2:04 pm", "22:04 pm"),
            sample.replace("2:04 pm", "오후 2:04 pm"),
        ):
            self.assertEqual(slot_text.opening(bad), "SKIP")

    def test_fallback_does_not_use_merchant_truth(self):
        for value in (
            "SKIP",
            "02:03",
            "14:00",
            "14:08",
            "22:02",
            "14:3",
            "14:59",
            "99:99",
        ):
            self.assertEqual(guess(value), 4)
        self.assertEqual([guess(f"14:0{i}") for i in range(1, 8)], list(range(1, 8)))
        choices = woo_inputs()
        self.assertEqual(
            choices["woo/description"][:24],
            [clock(row["start"]) for row in panel()[:24]],
        )
        self.assertEqual(choices["woo/description"][24:28], ["SKIP"] * 4)
        self.assertEqual(choices["woo/markdown"][:24].count("SKIP"), 8)


class SlotScreens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads(SCREEN.read_bytes())
        cls.report = json.loads(REPORT.read_bytes())

    def test_every_lane_has_one_saved_read_and_matching_trace(self):
        frozen = plan(predictions())
        validate(frozen)
        self.assertEqual(len(frozen["lanes"]), 16)
        self.assertEqual(self.raw["lanes"], frozen["lanes"])
        self.assertEqual(score(self.raw), self.report)
        self.assertEqual(self.report["reads"], 512)
        count = 0
        for i, (case, original) in enumerate(
            zip(self.raw["cases"], frozen["cases"], strict=True)
        ):
            self.assertEqual({k: case[k] for k in original}, original)
            for expected, job in zip(case["due"], case["jobs"], strict=True):
                self.assertEqual(expected * 1000, job["due"])
                self.assertTrue(job["scheduled"])
                frames = decode(job["frames"])
                self.assertEqual(encode(frames), job["frames"])
                self.assertLess(frames[0][0], case["activated"])
                self.assertGreaterEqual(frames[-1][0], case["deadline"])
                self.assertGreaterEqual(job["read"], job["due"] + 150)
                self.assertIn(job["revision"], [1, 2, 3])
                if job["read"] < case["activated"] - 50:
                    self.assertEqual(job["revision"], 1)
                if job["read"] >= case["restored"]:
                    self.assertEqual(job["revision"], 3)
                if i >= 30:
                    self.assertIsNone(job["request"])
                if job["request"] is not None:
                    self.assertEqual(job["revision"], 2)
                    self.assertLess(job["read"], case["deadline"])
                    self.assertGreaterEqual(job["accepted"], job["request"])
                count += len(frames)
        self.assertEqual(count, self.report["samples"])

    def test_moving_the_same_read_keeps_its_cost_and_can_miss(self):
        raw = json.loads(slot_wait.SCREEN.read_bytes())
        self.assertEqual(
            slot_wait.score(raw), json.loads(slot_wait.REPORT.read_bytes())
        )
        report = slot_wait.score(raw)
        self.assertEqual(
            report["unknown"],
            sum(
                items.count("unknown")
                for group in report["groups"].values()
                for items in group.values()
            ),
        )
        self.assertEqual(len(raw["cases"]), 10)
        for case in raw["cases"]:
            start, middle = case["jobs"]
            self.assertEqual(middle["due"], start["due"] + 1000)
            if case["price"] == 700001:
                for job in case["jobs"]:
                    self.assertEqual(job["revision"], 2)
                    self.assertIsNone(job["request"])
        changed = copy.deepcopy(raw)
        changed["cases"][0]["due"][1] += 1
        with self.assertRaises(ValueError):
            slot_wait.score(changed)

    def test_fail_closed_on_bad_evidence(self):
        case = self.raw["cases"][0]
        job = case["jobs"][0]
        for change in (
            {"due": 20001},
            {"evidence": {}},
            {"scheduled": False},
            {"read": -2},
        ):
            with self.assertRaises(ValueError):
                inspect(job | change, case, case["due"][0])
        incomplete = copy.copy(self.raw)
        incomplete["cases"] = incomplete["cases"][:-1]
        with self.assertRaises(ValueError):
            score(incomplete)
        with self.assertRaises(ValueError):
            score(self.raw | {"max_gap": 900})

    def test_observed_pairs_and_report(self):
        display = payload()
        self.assertEqual(OUTPUT.read_bytes(), generate())
        for i, lane in enumerate(display["lanes"]):
            clean = [c["jobs"][i] for c in display["cases"] if c["kind"] == "clean"]
            self.assertEqual(len(clean), 24)
            self.assertEqual(
                sum(j["outcome"] == "hit" for j in clean),
                self.report["arms"][lane]["clean"]["hit"],
            )
        for family, pairs in self.report["clean_pairs"].items():
            for name, changes in pairs.items():
                self.assertEqual(
                    sorted(v for rows in changes.values() for v in rows),
                    sorted(c["id"] for c in panel()[:24]),
                )
                first, second = name.split("_to_")
                if not changes["unknown"]:
                    actual = (
                        self.report["arms"][family + "/" + second]["clean"]["hit"]
                        - self.report["arms"][family + "/" + first]["clean"]["hit"]
                    )
                    self.assertEqual(
                        len(changes["gained"]) - len(changes["lost"]), actual
                    )

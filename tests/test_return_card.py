"""Offline controls for published posts, reader pairing and the final display guard."""

import hashlib
import json
import sqlite3
import unittest
from collections import Counter, defaultdict
from contextlib import closing
from copy import deepcopy
from itertools import product
from unittest.mock import patch

from optional import return_card as study
from tools import sale_card
from tools.cart_window import allowed

ROLES = ("admin", "author")
LAYOUTS = ("ko", "revised", "en", "ja")
STYLES = ("plain", "micro", "jsonld", "labels", "both")
PHASES = ("queued", "final", "again")
# Hand-labelled trajectory for a reader that understands the current post.
# Nonzero numbers are exact observed totals for candidates.
EXPECTED = {
    "open": (99000, 99000, "duplicate"),
    "late": ("public",) * 3,
    "next": ("public",) * 3,
    "over": ("cart",) * 3,
    "revoked": ("consent",) * 3,
    "cap": ("consent",) * 3,
    "stale": ("stale",) * 3,
    "new_total": (99000, 98000, "duplicate"),
    "new_fee": (99000, "cart", "cart"),
    "shortened": (99000, "late", "late"),
    "stopped": (99000, "consent", "consent"),
    "earlier_limit": (99000, 99000, "duplicate"),
}


def supported(role, reader, layout):
    mode, sep, style = reader.partition(":")
    if not sep:
        if mode in ("micro", "jsonld"):
            return role == "admin"
        return layout == "ko" or mode != "fixed"
    if mode == "all" or layout == "ko":
        return True
    return style in ("labels", "both") or (
        role == "admin" and style in ("micro", "jsonld")
    )


class ReturnCard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.initial = json.loads(
            study.REPORT.with_name("return-card-first.json").read_bytes()
        )
        cls.standard = json.loads(study.REPORT.read_bytes())
        cls.paired = json.loads(study.PAIRED.read_bytes())

    def test_offline_replay_and_chronology(self):
        self.assertLess(self.initial["base"], self.standard["base"])
        self.assertLess(self.standard["base"], self.paired["base"])
        with (
            patch.object(study, "store", side_effect=AssertionError),
            patch.object(study, "screen", side_effect=AssertionError),
        ):
            for run in (self.standard, self.paired):
                self.assertEqual(study.verify(run), run["summary"]["final"])
                self.assertEqual(run["orders"], 0)
                sequence = [
                    run["base"] * 1000,
                    run["approval"]["start"],
                    run["edit_ms"],
                ]
                for phase in PHASES:
                    screen = run[phase]["screen"]
                    sequence.extend(
                        [
                            run[phase]["start"],
                            run[phase]["finish"],
                            screen["from"],
                            screen["to"],
                        ]
                    )
                self.assertEqual(sequence, sorted(sequence))
                self.assertLessEqual(sequence[-1], (run["base"] + 60) * 1000)

    def test_failed_preflight_stays_a_failure(self):
        run = self.initial
        with self.assertRaises(ValueError):
            study.verify(run)
        self.assertEqual(run["approval"]["count"], 672)
        self.assertEqual(run["orders"], 0)
        for stage in ("old", "fresh"):
            identifiers = Counter(
                sale_card.inspect_card(p["body"])["identifier"]
                for p in run[stage].values()
            )
            self.assertEqual(
                identifiers,
                {"EVENT-4": 120} if stage == "old" else {"EVENT-4": 80, "EVENT-5": 40},
            )
        for phase in PHASES:
            self.assertEqual(run[phase]["screen"]["seen"], [0] * 672)
            self.assertEqual(
                Counter(row[1] for row in run[phase]["rows"]),
                {"permission": 336, "public": 84, "consent": 84, "unknown": 168},
            )
            self.assertEqual(run["summary"][phase], study.summarize(run, phase))
        # Reconstruct the uppercase trial rather than silently rewriting its IDs.
        t = run["base"]
        grant = study.approved(t)
        self.assertTrue(allowed(grant, t, t))
        grant["campaign"] = "EVENT-4"
        self.assertFalse(allowed(grant, t, t))
        offer = sale_card.inspect_card(run["fresh"]["admin-ko-plain-open"]["body"])
        self.assertEqual(
            study.consider(None, t, grant, offer, "open", t, False), ("permission", 0)
        )

    def test_posts_preserve_identity_and_filter_by_role(self):
        for run in (self.standard, self.paired):
            self.assertEqual(run["initial"], run["update"])
            self.assertEqual(
                run["initial"]["roles"],
                {
                    "admin": {"unfiltered": True, "filter": False},
                    "author": {"unfiltered": False, "filter": True},
                },
            )
            self.assertEqual(len({r["id"] for r in run["old"].values()}), 120)
            for key, entry in run["fresh"].items():
                role, _, style, kind = key.split("-")
                before = run["old"][key]
                self.assertEqual(entry["id"], before["id"])
                old = sale_card.inspect_card(before["body"])
                fresh = sale_card.inspect_card(entry["body"])
                self.assertEqual((old["price"], fresh["price"]), ("105000", "95000"))
                self.assertEqual(old["identifier"], "event-4")
                self.assertEqual(
                    fresh["identifier"], "event-5" if kind == "next" else "event-4"
                )
                self.assertEqual(
                    old["validThrough"] == fresh["validThrough"], kind == "late"
                )
                for version in (before, entry):
                    for raw in (version["saved"], version["body"]):
                        self.assertEqual(
                            "itemprop=" in raw,
                            role == "admin" and style in ("micro", "both"),
                        )
                        self.assertEqual(
                            "data-ow-field=" in raw, style in ("labels", "both")
                        )
                        self.assertEqual(
                            "<script" in raw, role == "admin" and style == "jsonld"
                        )

    def test_chromium_post_pixels_across_all_five_styles(self):
        self.assertNotIn("postPixels", self.initial["final"]["screen"])
        # Preserve replay of the earlier unpaired capture even if the browser
        # starts recording postPixels in a subsequent unpaired measurement.
        legacy = deepcopy(self.standard)
        legacy["final"]["screen"].pop("postPixels", None)
        study.verify(legacy)
        screen = self.paired["final"]["screen"]
        self.assertEqual(screen["visible_match"], 120)
        groups = defaultdict(dict)
        for key, pixel in zip(self.paired["fresh"], screen["postPixels"], strict=True):
            role, layout, style, kind = key.split("-")
            groups[role, layout, kind][style] = pixel
        self.assertEqual(len(groups), 24)
        for key, group in groups.items():
            with self.subTest(group=key):
                self.assertEqual(set(group), set(STYLES))
                self.assertEqual(len(set(group.values())), 1)
        self.assertEqual(len(set(screen["postPixels"])), 12)

    def test_reader_and_role_do_not_leak_into_the_paired_parser(self):
        for role, layout, style in product(ROLES, LAYOUTS, STYLES):
            raw = self.paired["fresh"][f"{role}-{layout}-{style}-open"]["body"]
            for mode in ("fixed", "all"):
                method = mode
                if role == "admin" and style in ("micro", "both"):
                    method = "micro"
                elif style in ("labels", "both"):
                    method = "labels"
                elif role == "admin" and style == "jsonld":
                    method = "jsonld"
                with patch.object(
                    study, "inspect_card", wraps=sale_card.inspect_card
                ) as inspect:
                    result = study.follow(raw, mode)
                    inspect.assert_called_once_with(raw, method)
                self.assertEqual(
                    result is not None, supported(role, mode + ":" + style, layout)
                )
                self.assertEqual(
                    study.source_key(role, layout, mode + ":" + style, "new_total"),
                    f"{role}-{layout}-{style}-open",
                )

    def test_exact_outcomes_for_every_position_and_stage(self):
        for run, paired in ((self.standard, False), (self.paired, True)):
            readers = (
                [f"{mode}:{style}" for mode in ("fixed", "all") for style in STYLES]
                if paired
                else ["fixed", "all", "micro", "jsonld", "labels", "both", "fallback"]
            )
            order = list(product(ROLES, readers, LAYOUTS, EXPECTED))
            self.assertEqual(order, list(study.requests(paired)))
            self.assertEqual(len(order), 960 if paired else 672)
            for i, (role, reader, layout, case) in enumerate(order):
                values = (
                    EXPECTED[case]
                    if supported(role, reader, layout)
                    else ("unknown",) * 3
                )
                for phase, value in zip(PHASES, values, strict=True):
                    first = values[0] if isinstance(values[0], str) else "candidate"
                    status, amount = (
                        (value, 0) if isinstance(value, str) else ("candidate", value)
                    )
                    self.assertEqual(run[phase]["rows"][i], [first, status, amount])
                    self.assertEqual(run[phase]["screen"]["seen"][i], amount)

    def test_no_extra_reads_without_authorization(self):
        t = self.standard["base"]
        offer = study.terms(t, "open")
        with patch.object(
            study, "merchant", side_effect=AssertionError("No cart allowed")
        ):
            for case in ("revoked", "cap", "late", "next"):
                self.assertEqual(
                    study.consider(
                        None, t, study.approved(t), study.terms(t, case), case, t, False
                    )[1],
                    0,
                )
            self.assertEqual(
                study.consider(None, t, study.approved(t), offer, "stopped", t, True),
                ("consent", 0),
            )
            self.assertEqual(
                study.consider(None, t, study.approved(t), None, "open", t, True),
                ("unknown", 0),
            )

    def test_recheck_corrects_totals_and_commits_only_accepted_results(self):
        t = self.standard["base"]
        with closing(sqlite3.connect(":memory:")) as db:
            for case, trajectory in EXPECTED.items():
                grant = study.approved(t) | {
                    "permission": "demo-" + case.replace("_", "-")
                }
                offer = study.terms(t, case)
                actual = []
                for final in (False, True, True):
                    status, price = study.consider(
                        db, t, grant, offer, case, t + 1, final
                    )
                    actual.append(price if status == "candidate" else status)
                self.assertEqual(tuple(actual), trajectory, case)
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM decided").fetchone(), (3,)
            )

    def test_user_deadline_bounds_the_later_public_offer(self):
        t = self.standard["base"]
        for elapsed, status in ((60, "candidate"), (61, "consent")):
            grant = study.approved(t)
            observed, _ = study.consider(
                None,
                t,
                grant,
                study.terms(t, "open"),
                "earlier_limit",
                t + elapsed,
                False,
            )
            self.assertEqual(observed, status)
            self.assertEqual(grant["expires"], t + 120)

    def test_40_real_openclaw_text_excerpts(self):
        capture = json.loads(
            study.REPORT.with_name("return-agent-card.json").read_bytes()
        )["capture"]
        expected = {
            "sku": "LAMP-1",
            "identifier": "EVENT-4",
            "price": "95000",
            "priceCurrency": "KRW",
            "validFrom": "2027-01-18T00:00:00Z",
            "validThrough": "2027-01-19T00:00:00Z",
        }
        self.assertEqual(len(capture["fetched"]), 40)
        fixed = 0
        for excerpt in capture["fetched"]:
            with self.subTest(mode=excerpt["mode"], text=excerpt["text"]):
                self.assertEqual(sale_card.from_text(excerpt["text"]), expected)
                try:
                    with_fixed = sale_card.from_text(excerpt["text"], ("ko",))
                except ValueError:
                    continue
                self.assertEqual(with_fixed, expected)
                fixed += 1
        self.assertEqual(fixed, 10)

    def test_bad_evidence_is_rejected_even_with_rehashed_fresh_posts(self):
        for path, value in (
            (("approval", "count"), 959),
            (("orders",), 1),
            (("paired",), False),
            (("initial", "roles", "admin", "filter"), True),
            (("old", "admin-ko-plain-open", "id"), 999),
            (
                ("fresh", "author-ko-labels-open", "body"),
                self.paired["fresh"]["author-ko-plain-open"]["body"],
            ),
            (
                ("fresh", "author-ko-labels-open", "saved"),
                self.paired["fresh"]["admin-ko-micro-open"]["saved"],
            ),
            (("edit_ms",), self.paired["approval"]["start"] - 1),
            (("final", "start"), self.paired["queued"]["screen"]["from"] - 1),
            (("queued", "screen", "id"), "again"),
            (("final", "screen", "frame"), "q" * 64),
            (("again", "screen", "frame"), self.paired["final"]["screen"]["frame"]),
            (("final", "screen", "postPixels", 3), "a" * 64),
            (("final", "screen", "postPixels"), []),
            (("final", "screen", "seen", 7), 99000),
            (("again", "screen", "refs", "99000"), "f" * 64),
            (("again", "rows", 0, 0), "unknown"),
        ):
            with self.subTest(path=path):
                run = deepcopy(self.paired)
                obj = run
                for field in path[:-1]:
                    obj = obj[field]
                obj[path[-1]] = value
                run["fingerprint"] = hashlib.sha256(
                    json.dumps(run["fresh"]).encode()
                ).hexdigest()
                with self.assertRaises(ValueError):
                    study.verify(run)

    def test_swapped_rejection_reasons_preserve_aggregate_scores_only(self):
        run = deepcopy(self.standard)
        decisions = run["final"]["rows"]
        decisions[8], decisions[9] = decisions[9], decisions[8]
        self.assertEqual(study.summarize(run, "final"), run["summary"]["final"])
        with self.assertRaises(ValueError):
            study.verify(run)

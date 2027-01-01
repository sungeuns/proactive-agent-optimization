"""Synthetic OfferCheck approval, isolated CLI and DailyWatch bundle tests."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from tools import offerwatch_renew_dailywatch_bundle as bundle
from tools import offerwatch_renew_offercheck as tool

PAIR = ("Buy 2 item(s) for $9.00", "買2件只需$9", "买2件只需$9.0")
SAVE = ("Buy 2 to save $1", "買2件慳$1.0", "买2件悭$1.00")


def event(n=1, **kwargs):
    return {
        "day": f"2026-10-{n:02d}",
        "shop": "Demo",
        "skus": ["A", "B"],
        "price_minor": [500, 100],
        "offers": [list(PAIR), []],
    } | kwargs


def lines(*events):
    return b"".join(tool.encode(e) + b"\n" for e in events)


def read(*events):
    return tool.read(io.BytesIO(lines(*events)))


class OfferParsing(unittest.TestCase):
    def test_whole_and_fractional_cross_language_terms(self):
        for language, terms in enumerate(tool.TERMS):
            for number, (prefix, suffix, saving) in enumerate(terms):
                for amount, value in (("9", 900), ("0.1", 10), ("1.23", 123)):
                    self.assertEqual(
                        tool.parse(language, prefix + amount + suffix),
                        (saving, value, number, amount),
                    )
        for trio in (PAIR, SAVE, ("2 for $9", "$9任揀2件", "$9任拣2件")):
            self.assertEqual(tool.evaluate(500, *trio), ("review", 900))

    def test_reject_unsupported_or_ambiguous_wording(self):
        for raw in (
            None,
            3,
            "",
            "00.9",
            "0",
            "-1",
            "1e2",
            "3.123",
            "3\n",
            "999999999",
            "9.0 VIP",
            "9 / 3 for $10",
            "９.０",
            "2" + " " * 260,
        ):
            text = "2 for $" + raw if isinstance(raw, str) else raw
            self.assertIsNone(tool.parse(0, text), text)
            self.assertEqual(tool.evaluate(500, text, *PAIR[1:]), ("hold", None))
        self.assertEqual(
            tool.evaluate(500, PAIR[0], SAVE[1], PAIR[2]), ("conflict", None)
        )
        self.assertEqual(
            tool.evaluate(500, "Buy 2 at $9.01", *PAIR[1:]), ("conflict", None)
        )
        self.assertEqual(tool.evaluate(500, PAIR[0], PAIR[2], PAIR[1]), ("hold", None))

    def test_range_includes_double_excludes_single(self):
        for amount, expected in (
            ("5", None),
            ("5.01", 501),
            ("10", 1000),
            ("10.01", None),
        ):
            self.assertEqual(
                tool.evaluate(
                    500, "2 For $" + amount, "買2件$" + amount, "买2件$" + amount
                ),
                ("range", None) if expected is None else ("review", expected),
            )
        for amount in (True, 0, -1, 1.0, tool.unit.MAX + 1):
            self.assertEqual(tool.evaluate(amount, *PAIR), ("hold", None))
        self.assertEqual(tool.evaluate(100, *SAVE), ("range", None))

    def test_empty_and_unknown_have_distinct_meanings(self):
        base = tool.inspect(event(offers=[[], []]))[2]
        self.assertEqual((base["two_minor"], base["basket_minor"]), (1000, 1100))
        for offers in (
            [None, []],
            [list(PAIR), None],
            [list(PAIR), list(PAIR)],
            [["", "", ""], []],
        ):
            meta = tool.inspect(event(offers=offers))[2]
            self.assertEqual(
                meta, {"day": "2026-10-01", "state": "hold", "two_minor": None}
            )


class Approval(unittest.TestCase):
    def test_approval_bound_to_all_fields_even_for_same_total(self):
        original = read(event())
        token = original[0][1]["id"]
        for kwargs in (
            {"shop": "Demo2"},
            {"day": "2026-11-01"},
            {"price_minor": [501, 100]},
            {"price_minor": [500, 101]},
            {"skus": ["B", "A"]},
            {"offers": [list(SAVE), []]},
            {"offers": [["2 for $9", *PAIR[1:]], []]},
            {"offers": [list(PAIR), None]},
        ):
            changed = read(event(**kwargs))
            self.assertNotEqual(changed[0][1].get("id"), token)
            with self.assertRaises(ValueError):
                tool.export(changed, [token])
            # The mutable objects returned to a caller can change after review.
            modified = read(event())
            modified[0][0].update(kwargs)
            with self.assertRaises(ValueError):
                tool.export(modified, [token])
        reordered = dict(reversed(list(event().items())))
        self.assertEqual(
            tool.export(read(reordered), [token]), tool.export(original, [token])
        )

    def test_modified_result_and_conflicting_in_memory_batch(self):
        rows = read(event(), event(2))
        token = rows[0][1]["id"]
        for changed in (
            {"day": "2026-02-28"},
            {"state": "hold"},
            {"two_minor": 901},
            {"two_minor": 900.0},
            {"basket_minor": 1100},
            {"basket_minor": 1000.0},
        ):
            modified = read(event())
            modified[0][1].update(changed)
            with self.assertRaises(ValueError):
                tool.export(modified, [token])
        for mixed in (
            rows[::-1],
            rows[:1] * 2,
            rows[:1] + read(event(2, shop="Demo2")),
            rows[:1] + read(event(2, skus=["B", "A"])),
        ):
            with self.assertRaises(ValueError):
                tool.export(mixed, [token])

    def test_boundaries_match_dailywatch_bundle_format(self):
        maximum = tool.unit.MAX
        rows = read(
            event(price_minor=[1, 1], offers=[[], []]),
            event(2, price_minor=[maximum, maximum], offers=[[], []]),
        )
        approved = [meta["id"] for _, meta in rows]
        result = bundle.parse(tool.export(rows, approved))
        self.assertEqual(
            [v["two_minor"] for v in bundle.feed(result)], [2, 2 * maximum]
        )

    def test_missing_duplicate_or_unknown_reject_entire_export(self):
        rows = read(event(), event(2))
        token = rows[0][1]["id"]
        for bad in (
            None,
            [],
            [None],
            [token, token],
            [token, "a" * 64],
            [token.upper()],
            token,
            {},
        ):
            with self.assertRaises(ValueError):
                tool.export(rows, bad)
        self.assertEqual(len(tool.export(rows, [token]).splitlines()), 3)

    def test_strict_event_shape_and_scope(self):
        for changes in (
            {"shop": "=sum"},
            {"shop": "S\nA"},
            {"skus": ["A", "A"]},
            {"skus": ["A", "x,y"]},
            {"day": "2026-02-29"},
            {"price_minor": [True, 100]},
            {"price_minor": [500, 0]},
            {"offers": [["one", "two"], []]},
            {"offers": [["x", "y", "慳" * 86], []]},
            {"customer": "unknown"},
        ):
            with self.assertRaises(ValueError):
                read(event(**changes))
        for second in (
            event(2),
            event(),
            event(3, shop="Z"),
            event(3, skus=["B", "A"]),
        ):
            with self.assertRaises(ValueError):
                read(event(2), second)

    def test_contaminated_stream_never_yields_a_partial_review(self):
        valid = lines(event())
        for bad in (
            b"",
            b"\xff",
            valid + b"\n",
            valid + b"{",
            valid.replace(b"500", b"5e2"),
            valid.replace(b"100", b"NaN"),
            valid.replace(b"{", b'{"day":"2026-10-01",'),
            b" " * 65537 + valid,
        ):
            with self.assertRaises(ValueError):
                tool.main(["review"], io.BytesIO(bad))

    def test_unapproved_date_stays_a_gap(self):
        rows = read(event(1, offers=[[], []]), event(2), event(3))
        csv = tool.export(rows, [rows[2][1]["id"], rows[0][1]["id"]])
        data = bundle.parse(csv)
        self.assertEqual(
            [r["day"] for r in bundle.feed(data)], ["2026-10-01", "2026-10-03"]
        )
        self.assertEqual(bundle.compare(data, 1000, 0, 1)["opportunities"], 0)


class Standalone(unittest.TestCase):
    def test_portable_review_to_bundle_and_private_monitor(self):
        # Preserve relative imports with the same package layout as a zip app.
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            app = root / "review.pyz"
            with ZipFile(app, "w") as writer:
                writer.writestr(
                    "__main__.py",
                    "from tools.offerwatch_renew_offercheck import run\nrun()\n",
                )
                writer.writestr("tools/__init__.py", "")
                for mod in (tool, tool.unit):
                    path = Path(mod.__file__)
                    writer.write(path, "tools/" + path.name)

            def call(raw, *args):
                return subprocess.run(
                    [sys.executable, "-I", "-B", "-S", app, *args],
                    input=raw,
                    cwd=root,
                    capture_output=True,
                    timeout=10,
                    check=False,
                )

            raw = lines(
                event(1, offers=[[], []]), event(2), event(3, offers=[None, []])
            )
            result = call(raw, "review")
            self.assertEqual(result.returncode, 0, result.stderr)
            one, two, held = map(json.loads, result.stdout.splitlines())
            self.assertNotIn("id", held)
            approved = root / "approve.json"
            approved.write_bytes(tool.encode([two["id"], one["id"]]))
            converted = call(raw, "convert", approved)
            self.assertEqual(converted.returncode, 0, converted.stderr)
            data = bundle.parse(converted.stdout)
            self.assertEqual(bundle.compare(data, 1000, 0, 1)["history"], 1)
            self.assertEqual(bundle.compare(data, 1000, 1, 1)["history"], 0)
            monitor = bundle.Monitor(
                {
                    "shop": "Demo",
                    "skus": ["A", "B"],
                    "watches": [{"id": "watch", "cap": 1000, "fee": 0, "repeat": True}],
                }
            )
            first, second = bundle.feed(data)
            self.assertEqual(monitor.step(first)["state"], "baseline")
            self.assertEqual(
                monitor.step(second)["candidates"], [{"id": "watch", "total": 1000}]
            )
            for bad in (
                raw.replace(b"Demo", b"Other"),
                raw + b"private-marker",
                raw.replace(b"9.00", b"9.0"),
            ):
                rejected = call(bad, "convert", approved)
                self.assertEqual(
                    (rejected.returncode, rejected.stdout, rejected.stderr),
                    (1, b"", b"hold\n"),
                )
            for invalid in (
                b"[]",
                b"null",
                tool.encode([one["id"], one["id"]]),
                b"\xff",
            ):
                approved.write_bytes(invalid)
                rejected = call(raw, "convert", approved)
                self.assertEqual(
                    (rejected.returncode, rejected.stdout, rejected.stderr),
                    (1, b"", b"hold\n"),
                )

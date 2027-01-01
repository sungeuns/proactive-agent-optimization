"""Public two-line quote checks using synthetic records and isolated approval lists."""

import io
import json
import tempfile
import unittest
from pathlib import Path

from tools import offerwatch_renew_dailywatch_bundle as bundle
from tools import offerwatch_renew_offercheck as wording
from tools import offerwatch_renew_offercheck_quote as quote


def event(
    index=1, *, shop="Test", skus=("A", "B"), a=500, b=100, left=900, reverse=False
):
    lines = [[skus[0], 2, left], [skus[1], 1, b]]
    return {
        "day": f"2026-10-{index:02d}",
        "shop": shop,
        "skus": list(skus),
        "price_minor": [a, b],
        "lines": lines[::-1] if reverse else lines,
        "basket_minor": left + b,
    }


def wire(*rows):
    return b"".join(json.dumps(r, separators=(",", ":")).encode() + b"\n" for r in rows)


def review(*rows):
    raw = quote.main(["quotes"], io.BytesIO(wire(*rows)))
    return [json.loads(line) for line in raw.splitlines()]


def accept(raw, tokens):
    with tempfile.TemporaryDirectory() as root:
        path = Path(root) / "local.json"
        path.write_bytes(
            tokens if type(tokens) is bytes else json.dumps(tokens).encode()
        )
        return quote.main(["accept", str(path)], io.BytesIO(raw))


class PublicQuote(unittest.TestCase):
    def test_line_order_has_no_effect_on_amount(self):
        for reversed_rows in (False, True):
            doc = event(reverse=reversed_rows)
            (meta,) = review(doc)
            token = meta.pop("id")
            self.assertRegex(token, r"^[0-9a-f]{64}$")
            self.assertEqual(
                meta,
                {
                    "day": "2026-10-01",
                    "state": "review",
                    "two_minor": 900,
                    "basket_minor": 1000,
                },
            )
            self.assertEqual(
                accept(wire(doc), [token]),
                b"day,shop,sku,price_minor,two_minor\n2026-10-01,Test,A,500,900\n2026-10-01,Test,B,100,\n",
            )

    def test_all_integer_pair_boundaries(self):
        for a in range(1, 15):
            for amount in range(2 * a + 2):
                doc = event(a=a, left=amount)
                if a < amount <= 2 * a:
                    self.assertEqual(review(doc)[0]["basket_minor"], amount + 100)
                else:
                    with self.assertRaises(ValueError):
                        review(doc)
        maximum = bundle.unit.MAX
        doc = event(a=maximum, b=maximum, left=maximum * 2)
        token = review(doc)[0]["id"]
        exported = bundle.parse(accept(wire(doc), [token]))
        self.assertEqual(next(bundle.feed(exported))["two_minor"], maximum * 2)

    def test_untrusted_money_and_quantity_types(self):
        for key, values in (
            ("a", (0, -1, False, 500.0, "500", bundle.unit.MAX + 1)),
            ("b", (0, True, 100.0, "100", bundle.unit.MAX + 1)),
            ("left", (900.0, False)),
        ):
            for value in values:
                row = event()
                if key == "left":
                    row["lines"][0][2] = value
                else:
                    row["price_minor"][int(key == "b")] = value
                with self.assertRaises(ValueError):
                    review(row)
        for index, pos, value in (
            (0, 1, 2.0),
            (1, 1, True),
            (1, 1, 1.0),
            (0, 1, 3),
            (1, 1, 2),
            (1, 2, 100.0),
        ):
            doc = event()
            doc["lines"][index][pos] = value
            with self.assertRaises(ValueError):
                review(doc)
        for total in (1000.0, True, "1000", 999, 1001):
            with self.assertRaises(ValueError):
                review(event() | {"basket_minor": total})

    def test_missing_unknown_or_mispriced_sku_never_passes(self):
        a, b = event()["lines"]
        for bad in (
            None,
            [],
            [a],
            [a, b, b],
            [a, a],
            [b, b],
            [a, ["C", 1, 100]],
            [a, ["B", 1]],
            [a, ["B", 1, 100, 0]],
            [["B", 2, 900], ["A", 1, 100]],
        ):
            with self.assertRaises(ValueError):
                review(event() | {"lines": bad})
        # Matching the receipt total cannot authorize an implicit B discount.
        for b_line in (99, 101):
            doc = event()
            doc["lines"][1][2] = b_line
            doc["basket_minor"] = 900 + b_line
            with self.assertRaises(ValueError):
                review(doc)

    def test_strict_days_scope_and_exact_fields(self):
        for wrong in (
            event(shop="=A"),
            event(skus=("A", "A")),
            event(skus=("A", "B,C")),
            event() | {"day": "2026-02-29"},
            event() | {"name": "unused"},
            event() | {"offers": [[], []]},
        ):
            with self.assertRaises(ValueError):
                review(wrong)
        for field in event():
            row = event()
            del row[field]
            with self.assertRaises(ValueError):
                review(row)
        for next_row in (
            event(1),
            event(2),
            event(3, shop="Other"),
            event(3, skus=("B", "A")),
        ):
            with self.assertRaises(ValueError):
                review(event(2), next_row)

    def test_bad_json_lines_and_no_partial_response(self):
        raw = wire(event())
        for bad in (
            b"",
            b"\xff",
            raw + b"\n",
            raw + b"{",
            raw.replace(b"{", b'{"shop":"Test",'),
            raw.replace(b"900", b"9e2"),
            raw.replace(b"1000", b"NaN"),
            b" " * 65537 + raw,
        ):
            with self.assertRaises(ValueError):
                quote.main(["quotes"], io.BytesIO(bad))

    def test_approval_is_bound_to_original_quote(self):
        token = review(event())[0]["id"]
        for altered in (
            event(2),
            event(shop="Other"),
            event(skus=("C", "D")),
            event(a=501),
            event(b=101),
            event(left=901),
            event(b=101, left=899),
            event(reverse=True),
        ):
            self.assertNotEqual(review(altered)[0]["id"], token)
            with self.assertRaises(ValueError):
                accept(wire(altered), [token])
        original = event()
        del original["lines"], original["basket_minor"]
        original["offers"] = [["2 for $9", "買2件$9", "买2件$9"], []]
        words = wording.inspect(original)[2]
        self.assertEqual(words["basket_minor"], 1000)
        with self.assertRaises(ValueError):
            accept(wire(event()), [words["id"]])

    def test_approval_file_is_all_or_nothing(self):
        raw = wire(event(1), event(2))
        token = review(event())[0]["id"]
        for tokens in (
            None,
            [],
            {},
            token,
            [token, token],
            [token, "a" * 64],
            [token, None],
            [token.upper()],
            b"",
            b"[",
            b"\xff",
            b" " * (bundle.unit.LIMIT + 1),
        ):
            with self.assertRaises(ValueError):
                accept(raw, tokens)

    def test_only_approved_days_reach_dailywatch(self):
        rows = [event(1, left=1000), event(2), event(3)]
        ids = [m["id"] for m in review(*rows)]
        selected = [ids[0], ids[2]]
        data = bundle.parse(accept(wire(*rows), selected))
        self.assertEqual(
            [r["day"] for r in bundle.feed(data)], ["2026-10-01", "2026-10-03"]
        )
        result = bundle.compare(data, 1000, 0, 1)
        self.assertEqual((result["runs"], result["opportunities"]), (2, 0))
        # Partial approval never bypasses validation of the entire submitted list.
        rows[1]["basket_minor"] += 1
        with self.assertRaises(ValueError):
            accept(wire(*rows), selected)

    def test_direct_csv_matches_the_watchers_exact_threshold(self):
        days = [event(1, left=1000), event(2, reverse=True), event(3)]
        ids = [m["id"] for m in review(*days)]
        converted = accept(wire(*days), ids[::-1])
        parsed = bundle.parse(converted)
        self.assertEqual(bundle.compare(parsed, 1000, 0, 1)["opportunities"], 1)
        self.assertEqual(bundle.compare(parsed, 1000, 1, 1)["opportunities"], 0)
        watcher = bundle.Monitor(
            {
                "shop": "Test",
                "skus": ["A", "B"],
                "watches": [{"id": "home", "cap": 1000, "fee": 0, "repeat": True}],
            }
        )
        signals = [watcher.step(row)["candidates"] for row in bundle.feed(parsed)]
        self.assertEqual(signals, [[], [{"id": "home", "total": 1000}], []])

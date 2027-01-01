"""Offline seller rendering, page binding and pre-cart candidate checks."""

import sys
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.lantern.board import NOW, PAGE, RULE, SALE, snapshot
from tools import lantern_board as b

HTML = SALE.render(public=True)
CANDIDATE = {"code": SALE.code, "end": SALE.end}


def check(html=HTML, *, watch=RULE, now=NOW, marked=True, permitted=True):
    return b.find(watch, html, now, marked=marked, permitted=permitted)


class SellerPage(unittest.TestCase):
    def test_same_visible_content_and_permission(self):
        plain = replace(SALE, marked=False)
        ordinary = plain.render(public=True)
        self.assertEqual(ordinary, HTML.replace(" data-ow-code", ""))
        self.assertEqual(b.parse(ordinary), plain)
        self.assertEqual(b.parse(HTML), SALE)
        for board in (SALE, plain):
            html = board.render(public=True)
            self.assertEqual(check(html, marked=board.marked), CANDIDATE)
            self.assertIsNone(check(html, marked=not board.marked))
            for wrong in (1, 0, None, "true"):
                self.assertIsNone(check(html, marked=wrong))
            for denied in (False, None, 1, "yes"):
                with self.assertRaises(ValueError):
                    board.render(public=denied)
                self.assertIsNone(check(html, marked=board.marked, permitted=denied))

    def test_wordpress_empty_attribute_and_layout_whitespace(self):
        changed = HTML.replace("data-ow-code>", 'data-ow-code="">')
        self.assertEqual(
            b.parse("\t " + changed.replace("\n", "\r\n\t ") + " \r"), SALE
        )
        self.assertEqual(check(changed), CANDIDATE)
        self.assertEqual(check(HTML.replace("\n", "")), CANDIDATE)

    def test_deadline_kst_day_boundary_and_leap_day(self):
        epoch = int(datetime(2028, 2, 28, 15, tzinfo=timezone.utc).timestamp())
        self.assertEqual(b.stamp(epoch), "2028-02-29 00:00:00 KST")
        offer = replace(SALE, end=epoch)
        text = offer.render(public=True)
        self.assertEqual(b.parse(text), offer)
        for stamp in (
            "2027-02-29 00:00:00 KST",
            "2028-02-29 24:00:00 KST",
            "2028-02-29 00:00:60 KST",
            "2028-02-29 00:00:00 UTC",
            "2028-02-29 00:00:00 +0900",
            "2001-02-01 00:00:00 KST",
        ):
            with self.assertRaises(ValueError):
                b.parse(text.replace(b.stamp(epoch), stamp))

    def test_invalid_code_timestamp_and_marker(self):
        for field, values in (
            (
                "code",
                (None, " ABCD1234", "BEAM123", "BEAM12345", "Beam1234", "BEAM１２３４"),
            ),
            ("end", (True, SALE.end + 0.5, -1, 0, 4200000000, 10**30)),
            ("marked", (1, "true", None)),
        ):
            for invalid in values:
                with (
                    self.subTest(field=field, invalid=invalid),
                    self.assertRaises(ValueError),
                ):
                    replace(SALE, **{field: invalid}).render(public=True)

    def test_invalid_members_and_duplicate_or_unordered_identities(self):
        for bad in (
            None,
            (),
            list(SALE.items),
            (list(SALE.items[0]),),
            ((10,),),
            ((10, "TEA-2", 9),),
            ((True, "TEA-1"),),
            ((0, "TEA-1"),),
            ((1000000000, "TEA-1"),),
            ((1.0, "TEA-1"),),
            ((1, "tea-1"),),
            ((1, "TEA-x"),),
            ((1, "A-2"),),
            ((1, "TEA-123456789"),),
            ((1, None),),
            ((10, "TEA-1"), (10, "TEA-2")),
            ((10, "TEA-1"), (11, "TEA-1")),
            SALE.items[::-1],
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                replace(SALE, items=bad).render(public=True)

    def test_count_and_last_row_validation_precedes_match(self):
        for bad in (
            HTML.replace("2개", "1개"),
            HTML.replace("2개", "3개"),
            HTML.replace("2개", "02개"),
            HTML.replace("2개", "0개"),
            HTML.replace("25 BEAM-17", "025 BEAM-17"),
            HTML.replace("2개", "3개").replace("</ul>", "<li>26 BEAM-17</li></ul>"),
            HTML.replace("2개", "3개").replace("</ul>", "<li>25 TEA-9</li></ul>"),
            HTML.replace("2개", "3개").replace("</ul>", "<li>1 TEA-9</li></ul>"),
            HTML.replace("</ul>", "<li>26 TEA-9</li></ul>"),
        ):
            with self.assertRaises(ValueError):
                b.parse(bad)
            self.assertIsNone(check(bad))

    def test_only_supported_whole_fragment(self):
        for bad in (
            None,
            "",
            b"html",
            HTML[:-1],
            HTML + HTML,
            "<!--old-->" + HTML,
            HTML + "<script></script>",
            HTML + "\0",
            HTML.replace("data-ow-code", 'data-ow-code="false"'),
            HTML.replace("data-ow-code", "data-ow-code data-ow-code"),
            HTML.replace("<li>", "<li hidden>"),
            HTML.replace("BEAM3172", "B&#69;AM3172"),
            HTML.replace("BEAM-17", "BEAM-17\u200b"),
        ):
            with self.assertRaises(ValueError):
                b.parse(bad)
            self.assertIsNone(check(bad))
        exact = HTML.ljust(32768)
        self.assertEqual(check(exact), CANDIDATE)
        self.assertIsNone(check(exact + " "))

    def test_exact_product_count_boundaries(self):
        for n in (1, 10, 100, 442):
            items = tuple((i, f"TEA-{i}") for i in range(1, n + 1))
            board = replace(SALE, items=items)
            text = board.render(public=True)
            self.assertEqual(b.parse(text), board)
            for pid, sku in (items[0], items[-1]):
                self.assertEqual(
                    check(text, watch=replace(RULE, item=pid, sku=sku)), CANDIDATE
                )
        with self.assertRaises(ValueError):
            replace(board, items=(*items, (443, "TEA-443"))).render(public=True)
        extra = text.replace("442개", "443개").replace(
            "</ul>", "<li>443 TEA-443</li></ul>"
        )
        self.assertIsNone(check(extra))

    def test_both_item_keys_and_valid_grant_required(self):
        for changes in (
            {"item": RULE.item + 1},
            {"sku": "BEAM-18"},
            {"item": 10},
            {"item": float(RULE.item)},
            {"merchant": "other!"},
            {"ceiling": True},
            {"postcode": "ABC"},
            {"country": "CA"},
            {"start": NOW + 1},
            {"until": NOW},
            {"until": float(RULE.until)},
        ):
            self.assertIsNone(check(watch=replace(RULE, **changes)))
        self.assertIsNone(check(watch=None))

    def test_separate_display_reserves(self):
        self.assertEqual(check(now=RULE.start), CANDIDATE)
        for t in (
            NOW + 0.5,
            True,
            RULE.start - 1,
            SALE.end * 1000 - 599,
            SALE.end * 1000,
        ):
            self.assertIsNone(check(now=t))
        self.assertEqual(check(now=SALE.end * 1000 - 600), CANDIDATE)
        self.assertEqual(check(watch=replace(RULE, until=NOW + 600)), CANDIDATE)
        self.assertIsNone(check(watch=replace(RULE, until=NOW + 599)))


class BoundPage(unittest.TestCase):
    def test_path_pins_page_only(self):
        self.assertEqual(
            PAGE.path(), "/wp/v2/pages/42?_fields=id,slug,status,link,content"
        )
        for changes in (
            {"merchant": "UPPER"},
            {"merchant": "a" * 49},
            {"slug": "x/y"},
            {"slug": "a" * 81},
            {"page": True},
            {"page": 0},
            {"page": 1000000000},
            {"link": None},
            {"link": ""},
            {"link": "x" * 2049},
        ):
            with self.assertRaises(ValueError):
                replace(PAGE, **changes).path()

    def test_merchant_freshness_and_route_are_independent(self):
        merchant, path, _, data = snapshot(HTML)
        self.assertEqual(PAGE.body(*snapshot(HTML)), HTML)
        self.assertEqual(PAGE.body(*snapshot("")), "")
        for meta in (
            ("other", path, True),
            (merchant, path + "&page=2", True),
            (merchant, path, 1),
            (merchant, path, False),
        ):
            with self.assertRaises(ValueError):
                PAGE.body(*meta, data)

    def test_public_page_fields(self):
        merchant, path, fresh, data = snapshot(HTML)
        for change in (
            {"status": "private"},
            {"slug": "previous"},
            {"link": PAGE.link + "other"},
            {"id": PAGE.page + 1},
            {"id": float(PAGE.page)},
            {"content": {"protected": True, "rendered": HTML}},
            {"content": {"protected": 0, "rendered": HTML}},
            {"content": {"protected": False, "rendered": None}},
            {"content": {"protected": False, "rendered": HTML.ljust(32769)}},
        ):
            with self.assertRaises(ValueError):
                PAGE.body(merchant, path, fresh, data | change)
        for key in data:
            missing = data.copy()
            del missing[key]
            with self.assertRaises((ValueError, KeyError)):
                PAGE.body(merchant, path, fresh, missing)


if __name__ == "__main__":
    unittest.main()

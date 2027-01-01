"""No network. Bound the public page count, scope and observations."""

import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from examples.lantern.window import LINK, NOW, WATCH, Page, example, item, response
from tools import lantern_window as w
from tools import lantern_window_tail as t


def reader(mode="tag", *, n=100, pages=1, permit=None, clock=None, transform=None):
    def fetch(url):
        p = int(url.split("&page=")[1])
        rows = [item(i) for i in range((p - 1) * 100 + 1, min(n, p * 100) + 1)]
        page = Page(WATCH.merchant, url, True, n, rows)
        return transform(page, p) if transform else page

    return w.lookup(
        WATCH,
        LINK,
        NOW - 1000,
        mode,
        clock=clock or (lambda: NOW),
        permit=permit or (lambda k: k == mode),
        fetch=fetch,
        max_pages=pages,
    )


class Reader(unittest.TestCase):
    def test_saturation(self):
        self.assertEqual(reader(n=100).state, "unseen")
        self.assertEqual(reader(n=101).state, "partial")
        self.assertEqual(reader(n=101, mode="pages", pages=2).state, "found")
        self.assertEqual(reader(n=442, mode="tagged", pages=5).requests, 2)
        self.assertEqual(reader(n=100, mode="tagged", pages=6).requests, 0)

    def test_disclosure_choice(self):
        for mode in w.PUBLIC:
            query = w.route(mode, NOW, WATCH.item)
            self.assertNotIn("include=", query)
            self.assertNotIn(WATCH.sku, query)
            self.assertNotIn(WATCH.postcode, query)
            self.assertEqual(query, w.route(mode, NOW, 9999))
        for mode in ("block", "one"):
            calls = Mock(return_value=False)
            self.assertEqual(reader(mode, permit=calls).requests, 0)
            calls.assert_called_once_with(mode)
            self.assertIn("include=101", w.route(mode, NOW, WATCH.item))
        self.assertEqual(reader("other").requests, 0)
        self.assertEqual(reader(permit=lambda m: 1).requests, 0)

    def test_ranges(self):
        for i, start in ((1, 1), (100, 1), (101, 101), (200, 101), (201, 201)):
            self.assertEqual(w.numbers(i), range(start, start + 100))
        for i in (True, 0, -1, "2", 999999901):
            with self.assertRaises(ValueError):
                w.numbers(i)
        self.assertEqual(reader("block", n=1).state, "hold")
        self.assertEqual(reader("one", n=1).state, "hold")

    def test_scope_between_pages(self):
        for pos, steps in enumerate(
            ([False], [True, False], [True, True, False], [True, True, True, False])
        ):
            it = iter(steps)
            result = reader("pages", n=101, pages=2, permit=lambda _, it=it: next(it))
            self.assertEqual((result.state, result.requests), ("hold", (pos + 1) // 2))
        for times in ([NOW, NOW - 1], [NOW, NOW, NOW + 5001]):
            self.assertEqual(reader(clock=iter(times).__next__).state, "hold")

    def test_page_integrity(self):
        for delta in (
            {"merchant": "other"},
            {"path": "wrong"},
            {"fresh": 1},
            {"total": 103},
            {"rows": []},
            {"total": True},
        ):
            val = reader(
                "pages",
                n=101,
                pages=2,
                transform=lambda page, p, d=delta: (
                    replace(page, **d) if p == 2 else page
                ),
            )
            self.assertEqual(val.state, "hold")
        for delta in (
            {"sku": "CUP-9"},
            {"id": 1},
            {"type": "variable"},
            {"permalink": "https://other.invalid/"},
            {"short_description": None},
            {"is_password_protected": True},
        ):

            def edit(page, p, d=delta):
                if p == 2:
                    page.rows[0].update(d)
                return page

            self.assertEqual(
                reader("pages", n=101, pages=2, transform=edit).state, "hold"
            )

    def test_competing_pages(self):
        for policy, max_shift in zip(t.POLICIES, (0, 1, 10, 10), strict=True):
            for shift in range(12):
                result = example(policy, shift)
                hit = shift <= max_shift
                self.assertEqual(result["cartChecks"], int(hit))
                self.assertEqual(len(result["requests"]), 2)
                if hit:
                    self.assertEqual(result["ready"]["krw"], 94200)
                else:
                    self.assertIsNone(result["ready"])
        self.assertEqual(example(permitted=False)["requests"], [])

    def test_overlaps(self):
        self.assertTrue(t.path(NOW, 101, "tail").endswith("offset=1"))
        self.assertTrue(t.path(NOW, 199, "tail").endswith("offset=99"))
        self.assertTrue(t.path(NOW, 200, "tail").endswith("page=2"))
        for n in (100, 201, 1, True):
            with self.assertRaises(ValueError):
                t.path(NOW, n, "tail")

    def test_page_race_error(self):
        for mutation in ("total", "duplicate", "alias", "order", "body", "fresh"):

            def fetch(url, flag=mutation):
                page = response(url, 1)
                if "offset=" not in url:
                    return page
                if flag == "total":
                    return replace(page, total=191)
                if flag == "fresh":
                    return replace(page, fresh=False)
                if flag == "duplicate":
                    page.rows[0] = page.rows[1]
                if flag == "order":
                    page.rows.reverse()
                if flag == "alias":
                    page.rows[0]["sku"] = "ALIEN-1"
                if flag == "body":
                    page.rows[9]["short_description"] = None
                return page

            result = t.two(
                WATCH,
                LINK,
                NOW - 1000,
                clock=lambda: NOW,
                permit=lambda _: True,
                fetch=fetch,
            )
            self.assertEqual(result.state, "hold", mutation)


if __name__ == "__main__":
    unittest.main()

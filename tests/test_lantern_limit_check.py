"""Seller-side readback of an entire page, with a separate authority."""

import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.lantern import limit as ex
from tools import lantern_limit_check as audit

PAGE = ex.PAGE


class LimitCheck(unittest.TestCase):
    def setUp(self):
        self.approved = audit.Approval(
            PAGE, 3, True, ex.shop.terms("html", 0, ids=ex.FLAVORS), True, ex.COPY[0]
        )
        self.raw = ex.bulletin(0, "marker")
        self.old = ex.bulletin(2, "marker")

    def observe(self, raw, *, source=None, clock=None, fetch=None):
        return audit.check(
            PAGE,
            source=source or (lambda: self.approved),
            clock=clock or (lambda: ex.NOW),
            fetch=fetch or (lambda _: ex.snapshot(raw)),
        )

    def test_detects_stale_content_against_seller_original(self):
        for result, raw in [
            ("match", self.raw),
            ("match", self.raw + "\n"),
            ("page", self.raw + "\n\n"),
            ("both", self.old),
            ("attribute", self.old.replace(ex.COPY[2], ex.COPY[0])),
            ("text", self.raw.replace(ex.COPY[0], ex.COPY[2])),
            ("missing", self.raw.replace(' data-ow-limit="0"', "")),
            ("invalid", self.raw.replace("data-ow-limit", "data-label")),
            ("page", self.raw.replace("104200", "104201")),
            ("page", self.raw.replace("TEA-51", "TEA-50")),
            ("page", self.raw.replace("5000원", "4000원")),
            ("page", self.raw + "<p>another</p>"),
        ]:
            with self.subTest(result=result):
                self.assertEqual(self.observe(raw), result)

    def test_approval_and_scope_before_any_io(self):
        fetch = Mock(side_effect=AssertionError)
        for data in (
            {"approved": False},
            {"approved": 1},
            {"page": replace(PAGE, page=177)},
            {"revision": 0},
            {"marked": 0},
            {"copy": "bad&tag"},
            {"offer": {}},
        ):
            self.assertEqual(
                self.observe(
                    None, fetch=fetch, source=lambda d=data: replace(self.approved, **d)
                ),
                "invalid",
            )
        self.assertEqual(
            self.observe(
                None, clock=lambda: self.approved.offer["end"] * 1000, fetch=fetch
            ),
            "invalid",
        )
        fetch.assert_not_called()

    def test_edits_reversions_and_expiry_during_check(self):
        for data in ({"revision": 5}, {"marked": False}, {"copy": ex.COPY[2]}):
            get = iter((self.approved, replace(self.approved, **data))).__next__
            self.assertEqual(self.observe(self.raw, source=get), "changed")
        revoke = iter((self.approved, replace(self.approved, approved=False))).__next__
        self.assertEqual(self.observe(self.raw, source=revoke), "invalid")
        self.assertEqual(
            self.observe(self.raw, clock=iter([ex.NOW, ex.NOW - 1]).__next__), "changed"
        )
        late = iter([ex.NOW, self.approved.offer["end"] * 1000]).__next__
        self.assertEqual(self.observe(self.raw, clock=late), "invalid")

    def test_public_read_is_bound_and_never_retried(self):
        for i, value in enumerate(("other", "/other", False, {})):
            response = list(ex.snapshot(self.raw))
            response[i] = value
            reader = Mock(return_value=tuple(response))
            self.assertEqual(self.observe(None, fetch=reader), "invalid")
            reader.assert_called_once_with(PAGE.path())
        self.assertEqual(
            self.observe(None, fetch=Mock(side_effect=TimeoutError)), "invalid"
        )

    def test_approval_is_frozen_across_callbacks(self):
        def mutate(_):
            self.approved.offer["limit"] = 2
            return ex.snapshot(self.raw)

        self.assertEqual(self.observe(None, fetch=mutate), "changed")

    def test_fixed_copy_also_requires_a_current_authority(self):
        self.approved = replace(self.approved, marked=False, copy=None)
        self.assertEqual(self.observe(ex.bulletin(0, "fixed")), "match")
        self.assertEqual(self.observe(ex.bulletin(2, "fixed")), "text")


if __name__ == "__main__":
    unittest.main()

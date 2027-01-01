"""Use two complete local snapshots to separate a new coupon from a new link."""

import sys
import unittest
from dataclasses import replace
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.lantern.board import NOW, RULE, SALE
from tools import lantern_board_digest as d

BASE = replace(SALE, code="PINE0001", items=SALE.items[:1])
EXPECTED = {"code": SALE.code, "end": SALE.end}


def page(*offers):
    return d.Digest(offers).render(public=True)


BEFORE = page(BASE)
AFTER = page(SALE)


def change(
    before=BEFORE,
    after=AFTER,
    *,
    watch=RULE,
    now=NOW,
    marked=True,
    permitted=True,
    **kw,
):
    return d.change(watch, before, after, now, marked=marked, permitted=permitted, **kw)


def catalog(n, links, *, long=False):
    def pair(i):
        if long:
            return 900000000 + i, f"ABCDEFGHIJKLMNO-{10000000 + i}"
        return 1000 + i, f"CX-{i}"

    return tuple(
        replace(
            SALE, code=f"CODE{i:04d}", items=tuple(pair(j) for j in range(i, links, n))
        )
        for i in range(n)
    )


class NewLinks(unittest.TestCase):
    def test_new_code_for_new_or_already_watched_product(self):
        old = replace(SALE, code=BASE.code)
        for previous in (BEFORE, page(old)):
            for policy in ("code", "pair"):
                self.assertEqual(change(previous, policy=policy), EXPECTED)

    def test_existing_code_new_product(self):
        before = page(replace(BASE, code=SALE.code))
        self.assertIsNone(change(before, policy="code"))
        self.assertEqual(change(before, policy="pair"), EXPECTED)
        self.assertEqual(change(before), EXPECTED)
        self.assertIsNone(change(AFTER, before))

    def test_same_pair_survives_reordering_extension_and_sibling_edits(self):
        old = page(BASE, SALE)
        for current in (
            SALE,
            replace(SALE, end=SALE.end + 100),
            replace(SALE, items=SALE.items[1:]),
            replace(SALE, items=(*SALE.items, (91, "BEAN-3"))),
        ):
            for policy in ("pair", "code"):
                self.assertIsNone(
                    change(old, page(current, BASE), policy=policy, limit=1)
                )

    def test_withdrawal_and_unrelated_changes(self):
        for other in (
            BASE,
            replace(BASE, code="BEAN1234"),
            replace(BASE, items=((101, "PLUM-4"),)),
        ):
            self.assertIsNone(change(AFTER, page(other)))
            self.assertIsNone(change(BEFORE, page(other)))

    def test_competing_codes_even_outside_modeled_limit(self):
        other = replace(SALE, code="VINE4444")
        for competitor in (other, replace(other, end=NOW // 1000 - 1)):
            current = page(SALE, competitor)
            self.assertIsNone(change(after=current))
            self.assertIsNone(change(after=current, limit=1))
        # The overlap vanished but the remaining product-code pair was already present.
        self.assertIsNone(change(page(other, SALE), AFTER))

    def test_interest_identity_must_be_consistent_across_both_snapshots(self):
        for item in ((RULE.item, "LOST-1"), (RULE.item + 1, RULE.sku)):
            other = replace(BASE, items=(item,))
            self.assertIsNone(change(page(other), AFTER))
            self.assertIsNone(change(BEFORE, page(other)))
        self.assertIsNone(change(watch=replace(RULE, item=RULE.item + 1)))
        self.assertIsNone(change(watch=None))

    def test_permission_and_exact_representation(self):
        a = page(replace(BASE, marked=False))
        b = page(replace(SALE, marked=False))
        self.assertEqual(change(a, b, marked=False), EXPECTED)
        self.assertIsNone(change(a, b))
        for before, after in ((a, AFTER), (BEFORE, b)):
            for marked in (False, True):
                self.assertIsNone(change(before, after, marked=marked))
        for denied in (None, 0, 1, "true", False):
            self.assertIsNone(change(permitted=denied))
            with self.assertRaises(ValueError):
                d.Digest((SALE,)).render(public=denied)
        for marker in (1, 0, None, "false"):
            self.assertIsNone(change(marked=marker))

    def test_inclusive_reserve_on_each_clock(self):
        end = SALE.end * 1000
        self.assertEqual(change(now=end - 600), EXPECTED)
        self.assertEqual(change(watch=replace(RULE, until=NOW + 600)), EXPECTED)
        self.assertIsNone(change(watch=replace(RULE, until=NOW + 599)))
        for t in (end - 599, end, RULE.start - 1, NOW + 0.5, False):
            self.assertIsNone(change(now=t))

    def test_policy_and_limit_are_strict(self):
        for policy in ("PAIR", "", "all", None, False, ["pair"]):
            self.assertIsNone(change(policy=policy))
        for limit in (-1, 0, 152, 1.0, True, "1", None):
            self.assertIsNone(change(limit=limit))


class CompleteDigest(unittest.TestCase):
    def test_overwrite_model_depends_on_which_notice_remains_first(self):
        for n in (1, 10, 100, 150):
            others = catalog(n, n)
            last = page(*others, SALE)
            first = page(SALE, *others)
            self.assertEqual(change(after=first, limit=1), EXPECTED)
            self.assertIsNone(change(after=last, limit=n))
            self.assertEqual(change(after=last, limit=n + 1), EXPECTED)
        # Compare two actual one-entry final snapshots under opposite write orders.
        self.assertEqual(change(after=page(SALE)), EXPECTED)
        self.assertIsNone(change(after=page(others[-1])))

    def test_new_link_in_overwritten_entry(self):
        old = page(BASE, replace(SALE, items=SALE.items[:1]))
        current = page(BASE, SALE)
        self.assertIsNone(change(old, current, limit=1))
        self.assertEqual(change(old, current, limit=2), EXPECTED)
        self.assertIsNone(change(old, current, limit=2, policy="code"))

    def test_151_notices_and_450_links_together(self):
        offers = catalog(151, 450)
        text = page(*offers)
        self.assertIn("151건 · 상품 연결 450개", text)
        self.assertEqual(d.parse(text), d.Digest(offers))
        self.assertEqual(
            d.parse(text.replace("data-ow-code>", 'data-ow-code="">')).offers, offers
        )
        pid, sku = offers[-1].items[-1]
        watch = replace(RULE, item=pid, sku=sku)
        self.assertIsNone(change(after=text, watch=watch, limit=150))
        result = change(after=text, watch=watch, limit=151)
        self.assertEqual(result, {"code": offers[-1].code, "end": SALE.end})
        prior = page(*offers[:-1], replace(offers[-1], items=offers[-1].items[:-1]))
        self.assertEqual(change(prior, text, watch=watch), result)
        self.assertIsNone(change(prior, text, watch=watch, policy="code"))

    def test_notice_link_and_text_limits_are_independent(self):
        for offers in (
            catalog(152, 152),
            catalog(151, 451),
            catalog(151, 450, long=True),
        ):
            with self.assertRaises(ValueError):
                page(*offers)
            n = sum(len(o.items) for o in offers)
            title = f"<h2>공개 쿠폰 {len(offers)}건 · 상품 연결 {n}개</h2>"
            raw = "\n".join([title, *(o.render(public=True) for o in offers)])
            with self.assertRaises(ValueError):
                d.parse(raw)
        self.assertEqual(change(after=AFTER.ljust(32768)), EXPECTED)
        self.assertIsNone(change(after=AFTER.ljust(32769)))

    def test_offer_types_codes_markers_and_product_identities(self):
        for offers in (
            (),
            [SALE],
            (None,),
            (SALE, SALE),
            (BASE, replace(SALE, code=BASE.code, items=SALE.items[1:])),
            (BASE, replace(SALE, marked=False)),
            (BASE, replace(SALE, items=((10, "LEAF-2"),))),
            (BASE, replace(SALE, items=((80, "TEA-1"),))),
        ):
            with self.assertRaises(ValueError):
                d.Digest(offers).render(public=True)
        # A shared ID/SKU counts once per offer and only blocks that product.
        ordinary = page(BASE, SALE)
        self.assertIn("2건 · 상품 연결 3개", ordinary)
        self.assertEqual(change(after=ordinary), EXPECTED)
        tea = replace(RULE, item=10, sku="TEA-1")
        self.assertIsNone(
            change(page(replace(BASE, code="BEAN1234")), ordinary, watch=tea)
        )

    def test_missing_or_invalid_page_never_proves_absence(self):
        for bad in (
            None,
            "",
            b"no",
            SALE.render(public=True),
            AFTER.replace("1건", "2건"),
            AFTER.replace("1건", "01건"),
            AFTER.replace("연결 2개", "연결 1개"),
            AFTER.replace("연결 2개", "연결 3개"),
            AFTER.replace("<h3>", "<h4>"),
            AFTER[:-1],
            AFTER + AFTER,
            "<p>extra</p>" + AFTER,
        ):
            with self.assertRaises(ValueError):
                d.parse(bad)
            self.assertIsNone(change(bad, AFTER))
            self.assertIsNone(change(BEFORE, bad))

    def test_invalid_later_entry_cannot_hide_behind_a_limit(self):
        full = page(SALE, BASE)
        for bad in (
            full[:-1],
            full.replace(BASE.code, SALE.code),
            full.replace("대상 상품 1개", "대상 상품 2개"),
            full.replace("10 TEA-1</li>\n</ul>", "10 LEAF-7</li>\n</ul>"),
            full.replace("10 TEA-1</li>\n</ul>", "11 TEA-1</li>\n</ul>"),
            full.replace(f"data-ow-code>{BASE.code}", f">{BASE.code}"),
        ):
            self.assertNotEqual(bad, full)
            self.assertIsNone(change(after=bad, limit=1))
            with self.assertRaises(ValueError):
                d.parse(bad)


if __name__ == "__main__":
    unittest.main()

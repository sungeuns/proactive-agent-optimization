"""Exercise the paragraph adapter using only synthetic offline notices."""

import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from examples.lantern import limit as demo
from examples.lantern.board import PAGE, snapshot
from tools import lantern_limit as reader


class LimitNotice(unittest.TestCase):
    def test_three_modes_after_reopen_and_no_duplicate(self):
        for mode in ("rules", "fixed", "marker"):
            with self.subTest(mode=mode):
                status, item, total, reads, carts, again = demo.exercise(mode)
                self.assertEqual(
                    (status, reads, carts, again), ("ready", 3, 1, "spent")
                )
                self.assertEqual(item["sku"], "TEA-51×2 + TEA-52×1")
                self.assertEqual(
                    (item["without"], item["krw"], total), (312700, 297700, 297700)
                )

    def test_old_tag_new_text_discards_quote(self):
        self.assertEqual(
            demo.exercise("marker", "text"),
            ("unverified", None, 302700, 3, 1, "closed"),
        )

    def test_both_stale_are_indistinguishable_from_valid_notice(self):
        status, item, final, reads, carts, again = demo.exercise("marker", "stale")
        self.assertEqual((status, reads, carts, again), ("ready", 3, 1, "spent"))
        self.assertEqual((item["krw"], final), (297700, 302700))
        self.assertEqual(item, demo.exercise("marker")[1])

    def test_publication_requires_explicit_approval_and_supported_offer(self):
        offer = demo.shop.terms("html", 2, ids=demo.FLAVORS)
        with self.assertRaises(TypeError):
            reader.publish(offer)
        for decision in (1, 0, None, False, "yes"):
            with self.assertRaises(ValueError):
                reader.publish(offer, approved=decision)
        for edit in ({"limit": 3}, {"limit": False}, {"shipping": 1}, {"minimum": 1}):
            with self.assertRaises(ValueError):
                reader.publish(offer | edit, approved=True)

    def test_paragraph_limits_and_visible_text(self):
        for n in (1, 160):
            self.assertEqual(reader.paragraph(2, text="차" * n), f"<p>{'차' * n}</p>")
        for text in (
            "",
            " ",
            " 왼쪽",
            "오른쪽 ",
            "차" * 161,
            "두\n개",
            "두\t개",
            "두\u200b개",
            "<b>",
            "&",
            '"',
            "'",
            2,
        ):
            with self.assertRaises(ValueError):
                reader.paragraph(0, text=text)
        for limit in (-1, 1, 3, "2", 2.0, False, None):
            with self.assertRaises(ValueError):
                reader.paragraph(limit)
        with self.assertRaises(ValueError):
            reader.paragraph(2, marked=1)

    def test_same_visible_copy_and_equivalent_canonical_results(self):
        for cap in (2, 0):
            raw = demo.bulletin(cap, "rules")
            marked = demo.bulletin(cap, "marker")
            fixed = demo.bulletin(cap, "fixed")
            attribute = f' data-ow-limit="{cap}"'
            self.assertEqual(marked.count(attribute), 1)
            self.assertEqual(marked.replace(attribute, ""), raw)
            for mode, source in (
                ("rules", raw),
                ("marker", marked),
                ("fixed", fixed),
                ("live", fixed),
            ):
                self.assertEqual(reader.normalize(source, mode), (fixed, cap))

    def test_malformed_attribute_and_mode_confusion(self):
        marked = demo.bulletin(2, "marker")
        raw = demo.bulletin(2, "rules")
        attr = ' data-ow-limit="2"'
        for bad in (
            "",
            attr + attr,
            ' data-ow-limit=""',
            ' data-ow-limit="1"',
            ' data-ow-limit="02"',
            " data-ow-limit=2",
        ):
            with self.assertRaises(ValueError):
                reader.normalize(marked.replace(attr, bad), "marker")
        for mode in ("rules", "fixed", "model", "hybrid", "live", "unknown"):
            with self.assertRaises(ValueError):
                reader.normalize(marked, mode)
        for mode in ("fixed", "live", "unknown"):
            with self.assertRaises(ValueError):
                reader.normalize(raw, mode)

    def test_template_validated_before_inference(self):
        raw = demo.bulletin(2, "rules")
        infer = Mock(return_value=0)
        for bad in (
            raw.replace("TEA-51", "TEA-52"),
            raw.replace("최소 2개", "최소 1개"),
            raw.replace("무료배송", "착불"),
            raw.replace(demo.COPY[2], "<b>차</b>"),
            raw + "\n<p>추가 조건</p>",
            "x" * 32769,
            "",
            b"body",
        ):
            with self.assertRaises(ValueError):
                reader.normalize(bad, "model", infer=infer)
        infer.assert_not_called()

    def test_model_selection_abstention_and_result_domain(self):
        plain = demo.bulletin(2, "rules")
        text = "할인 개수는 추후 안내합니다."
        unclear = plain.replace(demo.COPY[2], text)
        infer = Mock(return_value=0)
        self.assertEqual(reader.normalize(plain, "hybrid", infer=infer)[1], 2)
        with self.assertRaises(ValueError):
            reader.normalize(unclear, "rules", infer=infer)
        infer.assert_not_called()
        self.assertEqual(reader.normalize(unclear, "hybrid", infer=infer)[1], 0)
        infer.assert_called_once_with(text)
        self.assertEqual(reader.normalize(plain, "model", infer=infer)[1], 0)
        infer.assert_called_with(demo.COPY[2])
        for mode in ("model", "hybrid"):
            for bad in (
                None,
                0,
                "use",
                Mock(return_value=True),
                Mock(return_value=None),
                Mock(return_value="0"),
                Mock(return_value=3),
            ):
                with self.assertRaises(ValueError):
                    reader.normalize(unclear, mode, infer=bad)
        with self.assertRaises(TimeoutError):
            reader.normalize(plain, "model", infer=Mock(side_effect=TimeoutError))

    def test_bound_origin_route_and_visibility_before_model(self):
        html = demo.bulletin(2, "rules")
        merchant, route, _, data = snapshot(html)
        infer = Mock(return_value=2)
        for response in (
            ("other", route, True, data),
            (merchant, route + "x", True, data),
            (merchant, route, False, data),
            (merchant, route, True, data | {"link": "https://other.invalid/"}),
            (merchant, route, True, data | {"status": "draft"}),
            (
                merchant,
                route,
                True,
                data | {"content": {"protected": True, "rendered": html}},
            ),
        ):
            read = reader.adapt(PAGE, "model", Mock(return_value=response), infer=infer)
            with self.assertRaises(ValueError):
                read(route)
        infer.assert_not_called()
        fetch = Mock()
        with self.assertRaises(ValueError):
            reader.adapt(PAGE, "rules", fetch)(route + "x")
        fetch.assert_not_called()

    def test_cache_is_per_wake_and_only_for_equal_raw_html(self):
        raw = demo.bulletin(2, "rules")
        response = snapshot(raw)
        fetch = Mock(return_value=response)
        infer = Mock(return_value=2)
        observed = []
        for _ in range(2):
            read = reader.adapt(
                PAGE, "model", fetch, infer=infer, observe=observed.append
            )
            returned = read(PAGE.path())
            returned[-1]["content"]["rendered"] = ""
            self.assertEqual(PAGE.body(*read(PAGE.path())), demo.bulletin(2, "fixed"))
            self.assertEqual(PAGE.body(*response), raw)
            with self.assertRaises(ValueError):
                read(PAGE.path())
        self.assertEqual((fetch.call_count, infer.call_count, observed), (4, 2, [2, 2]))
        changed = snapshot(raw.replace(demo.COPY[2], "두 개까지만 할인합니다."))
        read = reader.adapt(
            PAGE, "model", Mock(side_effect=[response, changed]), infer=infer
        )
        read(PAGE.path())
        with self.assertRaises(ValueError):
            read(PAGE.path())
        self.assertEqual(infer.call_count, 3)

    def test_failed_first_read_cannot_resume_with_another_decision(self):
        fetch = Mock(return_value=snapshot(demo.bulletin(2, "rules")))
        infer = Mock(side_effect=[None, 0])
        read = reader.adapt(PAGE, "model", fetch, infer=infer)
        for _ in range(2):
            with self.assertRaises(ValueError):
                read(PAGE.path())
        self.assertEqual(infer.call_count, 1)


if __name__ == "__main__":
    unittest.main()

"""Plain visible-text baseline. The earlier examples are development data."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.lantern_channel_plain import plain

SKU = "CUP-225"
END = "2031-11-11 11:11:11 KST"


def sample(body):
    return plain(f"<article>{body}<p>{END}</p></article>", SKU)


class Plain(unittest.TestCase):
    def test_prior_templates_with_code_permutation(self):
        for f in ("bulletins", "bulletin-extra"):
            path = ROOT / "examples/lantern" / (f + ".json")
            for record in json.loads(path.read_text()):
                for code, alt in (("MOSS1033", "FELT8821"), ("FELT8821", "MOSS1033")):
                    with self.subTest(case=record["id"], code=code):
                        body = record["html"].format(
                            sku=SKU, end=END, code=code, other=alt
                        )
                        self.assertEqual(plain(body, SKU), code)

    def test_plain_only_and_strict(self):
        body = f"<p>{SKU} <b>MOSS1033</b> {END}</p>"
        for html in (
            None,
            b"abc",
            body.replace("<b>", "<b data-ow-code>"),
            body.replace(SKU, SKU + "0"),
            body.replace("KST", "PST"),
            body.replace("MOSS1033", "MOSS1033 MOSS1033"),
            body + "<aside>BLUE1234 GRAY7123</aside>",
            body + "<script>alert(0)</script>",
            body + "<!--x-->",
            body + "<div>" * 250,
            body + "a" * 4097,
            body + "x" * 501,
        ):
            with self.subTest(html=str(html)[:48]):
                self.assertIsNone(plain(html, SKU))

    def test_only_known_woo_normalizations(self):
        start = f"<section><p>{SKU}<br /><strong>FELT8821</strong></p>"
        self.assertEqual(
            plain(start + f"<p><small>{END}</small></section>", SKU), "FELT8821"
        )
        self.assertIsNone(plain(start + f"<p>{END}</section>", SKU))

    def test_ambiguous_or_no_matching_product(self):
        for body in (
            f"<p>{SKU} 쿠폰 BLUE9442 또는 GRAY8154</p>",
            f"<h3>{SKU}</h3><p>신규 쿠폰 BLUE9442</p><p>신규 쿠폰 GRAY8154</p>",
            f"<p>{SKU}</p><p>MUG-33 전용 BLUE9442</p>",
            f"<p>{SKU}</p><p>다른 상품용 쿠폰 BLUE9442</p>",
            f"<p>{SKU} 쿠폰 <s><b>BLUE9442</b></s></p>",
            f"<p>{SKU} 쿠폰 BLUE9442 사용이 불가합니다.</p>",
            f"<p>{SKU} 쿠폰 BLUE9442는 만료됐습니다.</p>",
            f"<p>{SKU} 쿠폰 BLUE9442 종료</p>",
            f"<p>{SKU}에 BLUE9442를 사용할 수 없습니다.</p>",
            f"<p>{SKU} 쿠폰 BLUE9442를 쓸 수 있나요?</p>",
        ):
            with self.subTest(body=body):
                self.assertIsNone(sample(body))

    def test_corrections(self):
        for text in (
            "BLUE9442 대신 GRAY8154를 입력하세요",
            "BLUE9442가 아닌 GRAY8154",
            "기존 번호 BLUE9442, 새 번호 GRAY8154",
            "GRAY8154를 사용하세요. BLUE9442는 사용 금지",
            "새 쿠폰 GRAY8154. 기존 쿠폰 BLUE9442",
        ):
            self.assertEqual(sample(f"<p>{SKU} {text}</p>"), "GRAY8154")

    def test_different_row_column_and_description(self):
        self.assertEqual(
            sample(
                f"<table><tr><th>MUG-33</th><th>{SKU}</th></tr>"
                "<tr><td>MOSS1033</td><td>FELT8821</td></tr></table>"
            ),
            "FELT8821",
        )
        self.assertEqual(
            sample(
                f"<dl><dt>MUG-33</dt><dd>FELT8821</dd><dt>{SKU}</dt><dd>MOSS1033</dd></dl>"
            ),
            "MOSS1033",
        )


if __name__ == "__main__":
    unittest.main()

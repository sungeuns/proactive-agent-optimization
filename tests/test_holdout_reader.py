"""Synthetic examples for the offline reader, independent of the evaluation corpus."""

import json
import unittest

from optional.holdout_reader import read, read_control

SKU = "FOG-112"
UTC = "2031-01-01T00:00:00Z"
EXPECTED = (72000, 1924992000)
LINE = f"SKU {SKU} | KRW 72000 | Ends {UTC}"


def product(**changes):
    offer = {
        "@type": "Offer",
        "availability": "https://schema.org/InStock",
        "priceCurrency": "KRW",
        "price": "72000.00",
        "validThrough": "2031-01-01T09:00:00+09:00",
        **changes,
    }
    return {"@type": "Product", "sku": SKU, "offers": [offer]}


def script(*products):
    graph = {"@context": "https://schema.org", "@graph": products}
    return '<script type="application/ld+json">' + json.dumps(graph) + "</script>"


class ReaderTests(unittest.TestCase):
    def test_korean_definition_list(self):
        page = """
        <h1>무선 조명</h1><small>상품코드 FOG-112</small>
        <dl>
          <dt>정상가</dt><dd>85,000원</dd>
          <dt>판매가</dt><dd><b>72,000</b>&nbsp;원</dd>
          <dt>쿠폰 할인액</dt><dd>2,000원</dd>
          <dt>배송비</dt><dd>3,000원</dd>
          <dt>시작</dt><dd>2030.12.25 15:00:00 KST</dd>
          <dt>행사 종료</dt><dd>2031년 1월 1일 09:00:00 (KST)</dd>
        </dl>
        """
        self.assertEqual(read(page, SKU), EXPECTED)
        self.assertIsNone(read_control(page, SKU))

    def test_time_and_nested_phrasing(self):
        page = f"""
        <style>span {{color: blue}}</style>
        <main><h2>Lamp {SKU}</h2>
        <span hidden>KRW 90</span><del>KRW 85,000</del>
        <div class="sale-price"><b>₩</b>72,000</div>
        <p>Delivery KRW 3700</p>
        <p>Offer expires <time datetime="{UTC}">on New Year's Day</time></p>
        </main>
        """
        self.assertEqual(read(page, SKU), EXPECTED)

    def test_sale_period(self):
        page = (
            f"{SKU}<br>현재가 72,000원<br>할인 기간 "
            "2030-12-01 00:00:00 +0900 ~ 2031-01-01 09:00:00 +0900까지"
        )
        self.assertEqual(read(page, SKU), EXPECTED)

    def test_microdata_and_multiple_time_fields(self):
        page = f"""
        <div>{SKU}
          <meta itemprop="price" content="72000">
          <meta itemprop="priceCurrency" content="KRW">
          Starts <time datetime="2030-12-25T09:30:00+09:00">Christmas</time>
          Ends <time datetime="{UTC}">New Year's Day</time>
        </div>
        """
        self.assertEqual(read(page, SKU), EXPECTED)
        self.assertIsNone(read(page.replace("KRW", "USD"), SKU))

    def test_ambiguity_and_missing_information(self):
        for page in [
            LINE.replace(SKU, SKU + "0"),
            LINE.replace("KRW", "USD"),
            LINE.replace("Z", ""),
            LINE.replace(UTC, "2031-01-01"),
            LINE.replace(UTC, "2031-01-01T00:00Z"),
            LINE.replace(UTC, "2031-02-29T00:00:00Z"),
            LINE.replace("Ends", "Published"),
            LINE.replace("Ends", "Shipping deadline"),
            LINE.replace("Ends", "쿠폰 사용 만료"),
            LINE.replace("Ends", "Weekend"),
            LINE + "<p>KRW 70000</p>",
            LINE + "<p>Ends 2031-02-01T00:00:00Z</p>",
            LINE.replace("KRW 72000", "Shipping KRW 72000"),
        ]:
            with self.subTest(page=page):
                self.assertIsNone(read(page, SKU))

    def test_structured_precedence(self):
        unrelated = {**product(), "sku": "FOG-4"}
        page = script(unrelated, product()) + LINE.replace("72000", "177000")
        self.assertEqual(read(page, SKU), EXPECTED)
        self.assertEqual(read(script(product(price=72000)), SKU), EXPECTED)
        self.assertEqual(read(script({"@type": "Organization"}) + LINE, SKU), EXPECTED)

    def test_invalid_product(self):
        for item in [
            product(priceCurrency="USD"),
            product(price="72.50"),
            product(availability="OutOfStock"),
            product(validThrough="2030-12-31"),
            {**product(), "sku": "FOG-99"},
            {**product(), "offers": product()["offers"] * 2},
        ]:
            with self.subTest(item=item):
                self.assertIsNone(read(script(item) + LINE, SKU))
        self.assertIsNone(read(script(product(), product()), SKU))

    def test_control(self):
        self.assertEqual(
            read_control(f"<article>New<br>{LINE}<br>Details</article>", SKU), EXPECTED
        )
        self.assertEqual(read(LINE, SKU), EXPECTED)
        for page in [
            f"<script>{LINE}</script>",
            f'<p style="display:none">{LINE}</p>',
            f"<p>{LINE}</p><p>{LINE.replace('72000', '70000')}</p>",
            LINE.replace("KRW 72000", "₩72,000"),
            LINE.replace(" | ", "<br>"),
            "Ad: " + LINE,
        ]:
            with self.subTest(page=page):
                self.assertIsNone(read_control(page, SKU))

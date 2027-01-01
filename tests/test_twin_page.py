"""Check the standalone Twin page and byte-for-byte sample downloads."""

import csv
import io
import json
import re
import unittest
from copy import deepcopy
from unittest.mock import patch

from tools import twin_page as page


class TwinPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = page.render()

    def test_source_matches_page_and_code(self):
        self.assertEqual(page.PAGE.read_bytes(), self.html.encode())
        positions = [
            self.html.index((page.TOOLS / name).read_text(encoding="utf-8"))
            for name in (
                "twin.css",
                "launch.js",
                "twin.js",
                "patience.js",
                "pricewindow.js",
                "windowcap.js",
                "postage.js",
                "voucher.js",
                "relaytime.js",
                "splitfare.js",
                "clearwin.js",
                "twin_ui.js",
            )
        ]
        self.assertEqual(positions, sorted(positions))
        self.assertNotIn("@TWIN_", self.html)
        ids = re.findall(r' id="([^"]+)"', self.html.split("<script", 1)[0])
        self.assertEqual(len(ids), len(set(ids)))

    def test_samples_preserve_all_bytes(self):
        (encoded,) = re.findall(
            r'<script type="application/json" id="examples">([^<]+)</script>', self.html
        )
        samples = json.loads(encoded)
        self.assertEqual(set(samples), {"before", "after", "merchant", "postage"})
        for key, sample in samples.items():
            suffix = ".tsv" if key == "postage" else ".csv"
            self.assertEqual(
                sample.encode(), (page.EXAMPLES / (key + suffix)).read_bytes()
            )
            delimiter = "\t" if key == "postage" else ","
            rows = list(csv.DictReader(io.StringIO(sample), delimiter=delimiter))
            if key == "postage":
                self.assertEqual(rows[0]["free_shipping_threshold"], "KR:99500 KRW")
                self.assertEqual(rows[2]["shipping"], "KR:::3000 KRW")
            elif key == "merchant":
                self.assertEqual(
                    set(rows[0]),
                    {
                        "id",
                        "price",
                        "sale_price",
                        "sale_price_effective_date",
                        "availability",
                    },
                )
            else:
                self.assertEqual(len(rows), 9)
                self.assertEqual(
                    rows[0]["Price"], "119000" if key == "before" else "99500"
                )
            self.assertTrue(all("customer" not in field.lower() for field in rows[0]))

    def test_sample_cannot_end_json_element(self):
        attack = b"header\r\n</script><div>unexpected</div>\r\n"
        with patch.object(page.Path, "read_bytes", return_value=attack):
            html = page.render()
        self.assertNotIn("</script><div>unexpected", html)
        (encoded,) = re.findall(
            r'<script type="application/json" id="examples">([^<]+)</script>', html
        )
        self.assertEqual(json.loads(encoded)["after"].encode(), attack)

    def test_personal_request_is_optional_and_empty_on_load(self):
        body = self.html.split('<script type="application/json"', 1)[0]
        self.assertIn('href="#personal"', body)
        request = body.split('<details id="personal">', 1)[1].split("</details>", 1)[0]
        self.assertIn("내가 요청한 옵션만 다시 확인", request)
        self.assertEqual(
            re.findall(r'<input id="([^"]+)"', request),
            ["approved", "ceiling", "minFee", "country"],
        )
        self.assertEqual(request.count('autocomplete="off"'), 8)
        self.assertEqual(re.findall(r' value="([^"]+)"', request), ["0", "tsv", "csv"])
        self.assertNotIn("download", request)
        self.assertIn('id="personalDemo" hidden', request)
        self.assertIn('id="postageControls" hidden', request)
        self.assertIn('id="postageConsent" autocomplete="off" disabled', request)
        self.assertNotIn("checked", request)
        for term in (
            "Google 상품 파일의 배송 조건 적용",
            "무료배송 기준액과 같거나 높으면",
            "배송 국가 코드",
            "전국 단일 서비스",
            "옵션 SKU",
            "지역별 예외",
            "주소나 고객 정보",
            "free_shipping_threshold",
            "최대 20개",
            "예상 배송비",
            "면제 가능한 배송비",
            "추가 쿠폰",
            "최신 재고",
            "알림 권한",
            "익명 집계에 저장하지 않습니다",
        ):
            self.assertIn(term, request)

    def test_optional_merchant_step(self):
        body = self.html.split('<script type="application/json"', 1)[0]
        self.assertLess(body.index('id="output"'), body.index('id="deadlines"'))
        self.assertLess(body.index('id="deadlines"'), body.index('id="budget"'))
        self.assertIn('href="#deadlines"', body)
        self.assertIn('id="feedConsent" autocomplete="off"', body)
        self.assertIn('id="feedRun" class="primary" disabled', body)
        for term in (
            "Google 상품 id는 옵션 SKU",
            "현재 가격의 기준 시점",
            "같은 매장",
            "개인정보가 없고",
            "2,000행",
            "4 MiB",
            "시간대",
            "UTC",
            "익명 집계에 넣지 않습니다",
        ):
            self.assertIn(term, body)

    def test_display_experiment_has_four_separate_denominators(self):
        trial = self.html.split('<details id="deadlineTrial">', 1)[1].split(
            "</details>", 1
        )[0]
        self.assertGreater(
            self.html.index('id="deadlineTrial"'), self.html.index('id="deadlines"')
        )
        self.assertEqual(
            re.findall(
                r'<th scope="row">([^<]+)</th><td>([\d/]+)</td><td>([\d/]+)</td>', trial
            ),
            [
                ("마감 정확", "68/96", "96/96"),
                ("모두 같은 마감", "96/96", "96/96"),
                ("마감 오류", "68/96", "48/96"),
                ("배송비 초과·품절", "38/48", "48/48"),
            ],
        )
        for text in (
            "마감이 틀리면 어떻게 될까요?",
            "68회에서 96회",
            "1차 격리 화면",
            "자동 오류 대응은 껐습니다",
            "0.5초 이상",
            "승인 순서 24가지",
            "순서마다 4회",
            "사용자 파일과 무관",
        ):
            self.assertIn(text, trial)
        self.assertNotIn("bySku", trial)
        self.assertNotIn("offerBytes", trial)

    def test_mismatched_display_arms_or_invalid_timing_are_not_pooled(self):
        data = json.loads(page.DISPLAY.read_text(encoding="utf-8"))
        for scene in data["scenes"]:
            for mode in ("html", "json", "html_end", "json_end", "csv_end"):
                for metric in ("eligible", "received", "carts", "rejected"):
                    bad = deepcopy(data)
                    bad["scenes"][scene]["stats"][mode][metric] -= 1
                    with self.assertRaises(ValueError):
                        page.display_parts(bad)
        for key, value in (("minimumGap", 499), ("minimumSlack", 0)):
            bad = deepcopy(data)
            bad["scenes"]["swapped"][key] = value
            with self.assertRaises(ValueError):
                page.display_parts(bad)
        data["orders"] = 23
        with self.assertRaises(ValueError):
            page.display_parts(data)

    def test_budget_only_fixed_aggregates(self):
        data = json.loads(page.QUEUE.read_text(encoding="utf-8"))
        (encoded,) = re.findall(
            r'<script type="application/json" id="budgetData">([^<]+)</script>',
            self.html,
        )
        budget = json.loads(encoded)
        self.assertEqual(budget, page.budget(data["results"]))
        self.assertEqual(set(budget), {"closed", "one", "runs"})
        self.assertEqual((budget["closed"], budget["one"]), (3003, 1015))
        self.assertNotIn(data["digest"], self.html)
        for month in page.MONTHS:
            self.assertNotIn(data["pins"][month], self.html)
            self.assertNotIn(data["panels"][month]["flags"], self.html)
        self.assertEqual(set(budget["runs"]), {"100", "1000", "10000"})
        for cap, group in budget["runs"].items():
            self.assertEqual(len(group), 12)
            for mode, row in group.items():
                self.assertEqual(set(row), {"one", "same", "within", "checks"})
                for key, value in row.items():
                    self.assertEqual(
                        value,
                        sum(
                            data["results"][m]["runs"][cap][mode][key]
                            for m in page.MONTHS
                        ),
                    )
        for mode, same, within in (
            ("round", 29, 102),
            ("registration", 764, 928),
            ("fresh", 870, 900),
            ("unseen", 993, 1023),
        ):
            row = budget["runs"]["100"][mode]
            self.assertEqual(
                (row["checks"], row["same"], row["within"]), (4200, same, within)
            )
        self.assertEqual(budget["runs"]["100"]["unseen"]["one"], 341)
        self.assertEqual(budget["runs"]["100"]["fresh"]["one"], 287)
        for text in (
            "첫 하락 우선",
            "전날 조사값이 없어도 됩니다",
            "용량이나 바코드",
            "PriceCatcher",
            "CC BY 4.0",
            'id="budget"',
            "3,003건",
            "1,015건",
        ):
            self.assertIn(text, self.html)

    def test_budget_rejects_inconsistent_counts(self):
        results = json.loads(page.QUEUE.read_text(encoding="utf-8"))["results"]
        for field, value in (
            ("checks", 1401),
            ("same", -1),
            ("within", 0),
            ("one", True),
        ):
            bad = deepcopy(results)
            bad["2026-11"]["runs"]["100"]["fresh_retry"][field] = value
            with self.assertRaises(ValueError):
                page.budget(bad)
        results["2025-07"]["closed"] += 1
        with self.assertRaises(ValueError):
            page.budget(results)

    def test_standalone_seller_consent_and_explicit_save(self):
        body = self.html.split('<script type="application/json"', 1)[0]
        self.assertIn('href="#seller"', body)
        seller = body.split('<details id="seller">', 1)[1].split("</details>", 1)[0]
        self.assertEqual(seller.count('type="file"'), 1)
        self.assertEqual(seller.count('autocomplete="off"'), 6)
        self.assertNotIn("checked", seller)
        self.assertNotIn("download", seller)
        self.assertIn('id="sellerConsent" autocomplete="off" disabled', seller)
        self.assertIn('id="sellerResult" hidden', seller)
        self.assertLess(seller.index('id="sellerRun"'), seller.index('id="sellerSave"'))
        for notice in (
            "현재 자료를 공개할 권리",
            "모든 옵션의 SKU와 가격",
            "회원 등급·세금·지역",
            "개인 요청과 익명 집계",
            "자동 전송이나 Google 등록",
            "최대 2,000개",
        ):
            self.assertIn(notice, seller)

    def test_voucher_uses_shared_file_with_separate_permission(self):
        body = self.html.split('<script type="application/json"', 1)[0]
        self.assertIn('href="#voucher"', body)
        block = body.split('<details id="voucher">', 1)[1].split("</details>", 1)[0]
        self.assertNotIn('type="file"', block)
        self.assertNotIn("checked", block)
        self.assertEqual(block.count('autocomplete="off"'), 7)
        self.assertEqual(
            re.findall('value="([0-9]+)"', block),
            ["100000", "2000", "100000", "3000", "99000"],
        )
        for key in ("voucherConsent", "voucherRun", "voucherCopy"):
            self.assertRegex(block, f'id="{key}"[^>]* disabled>')
        for text in (
            "판매 가능한 모든 실물 옵션",
            "쿠폰 코드와 고객 정보",
            "익명 건수만 복사",
            "파일 선택만 공유",
        ):
            self.assertIn(text, block)

    def test_relaytime_is_local_and_defaults_match_public_and_private_clocks(self):
        body = self.html.split('<script type="application/json"', 1)[0]
        self.assertIn('href="#relaytime"', body)
        self.assertLess(body.index('id="voucher"'), body.index('id="relaytime"'))
        panel = body.split('<details id="relaytime">', 1)[1].split("</details>", 1)[0]
        self.assertNotIn('type="file"', panel)
        self.assertEqual(panel.count('autocomplete="off"'), 10)
        self.assertEqual(
            re.findall('value="([0-9]+)"', panel),
            ["2000", "1000", "5000", "4000", "25", "100000", "5"],
        )
        self.assertIn('id="relayAfter" value="after" checked', panel)
        self.assertEqual(panel.count('name="relayBasis"'), 2)
        self.assertIn('id="relayNext" role="status"', panel)
        for text in (
            "시작은 포함",
            "판매자와 공유하지 않는",
            "입력한 시간보다 더 많이",
            "알림을 보낼 권한",
        ):
            self.assertIn(text, panel)

    def test_splitfare_recovery_is_private_and_opt_in(self):
        body = self.html.split('<script type="application/json"', 1)[0]
        relay = body.split('<details id="relaytime">', 1)[1].split("</details>", 1)[0]
        self.assertIn('href="#splitfare"', relay)
        panel = body.split('<details id="splitfare">', 1)[1].split("</details>", 1)[0]
        panel, _ = panel.split('<div id="clearwin"', 1)
        self.assertIn('href="#clearwin"', panel)
        self.assertIn('id="splitResult" role="status"', panel)
        self.assertIn('id="splitRecovery" hidden', panel)
        self.assertIn("운영자가 상품에 대한 관심을 짐작", panel)
        self.assertIn("알림을 보내는 기능은 없습니다", panel)
        self.assertIn("이번 조건으로 원본 확인", panel)
        self.assertNotIn("checked", panel)
        self.assertNotIn("download", panel)
        self.assertNotIn('type="file"', panel)
        self.assertEqual(re.findall('value="([0-9]+)"', panel), ["12000", "101000"])
        self.assertEqual(panel.count('autocomplete="off"'), 4)

    def test_clearwin_is_a_separate_local_simulation(self):
        split = self.html.split('<details id="splitfare">', 1)[1].split(
            "</details>", 1
        )[0]
        panel = split.split('<div id="clearwin"', 1)[1]
        self.assertIn('role="status"', panel)
        self.assertIn("원본이 아직 도착하지 않았다면", panel)
        self.assertIn("A와 B는 쓸 수 없습니다", panel)
        self.assertEqual(panel.count('autocomplete="off"'), 3)
        self.assertEqual(
            re.findall('value="([0-9]+)"', panel), ["12000", "3000", "52", "60"]
        )
        self.assertEqual(panel.count('min="0" max="60" step="1"'), 2)
        self.assertNotIn("download", panel)
        self.assertNotIn('type="file"', panel)

    def test_pricewindow_separates_the_example_and_three_private_files(self):
        body = self.html.split('<script type="application/json"', 1)[0]
        self.assertLess(body.index('href="#pricewindow"'), body.index('id="inputs"'))
        panel = body.split('<details id="pricewindow">', 1)[1].split("</details>", 1)[0]
        self.assertEqual(
            re.findall(r'type="file" id="([^"]+)" hidden', panel),
            ["windowFirst", "windowSecond", "windowThird"],
        )
        self.assertIn('id="windowConsent" autocomplete="off" disabled', panel)
        self.assertIn('id="windowStatus" role="status"', panel)
        self.assertNotIn("checked", panel)
        self.assertNotIn("download", panel)
        self.assertEqual(panel.count('autocomplete="off"'), 7)
        for text in (
            "직전 최대 4일",
            "내 장바구니",
            "알림 권한",
            "그제부터 오늘까지",
            "고객·주문 정보 없는",
            "예시 상한은 적용하지 않습니다",
        ):
            self.assertIn(text, panel)

    def test_since_retry_is_synthetic_and_linked_inside_pricewindow(self):
        window = self.html.split('<details id="pricewindow">', 1)[1].split(
            "</details>", 1
        )[0]
        intro, panel = window.split('<div id="since"', 1)
        self.assertIn('href="#since"', intro)
        self.assertIn('role="status"', panel)
        self.assertIn('id="sincePrior" autocomplete="off"', panel)
        self.assertEqual(
            re.findall('value="([^"]+)"', panel),
            ["fee", "miss", "quiet", "unknown", "done"],
        )
        self.assertNotIn("<input", panel)
        self.assertNotIn("download", panel)
        for text in (
            "110,000원",
            "100,000원",
            "98,000원",
            "2,000원",
            "매장은",
            "내 기기는",
            "파일이나 개인 조건을 보내지 않습니다",
        ):
            self.assertIn(text, panel)

    def test_local_only_controls(self):
        html = self.html
        for policy in (
            "default-src 'none'",
            "connect-src 'none'",
            "form-action 'none'",
            "worker-src 'none'",
        ):
            self.assertIn(policy, html)
        self.assertEqual(
            re.findall(r'(?:src|href)="([^"#][^"]*)"', html), ["launch.ko.html"]
        )
        self.assertEqual(html.count('type="file"'), 8)
        self.assertEqual(html.count('type="checkbox"'), 11)
        self.assertEqual(html.count('type="file" id='), 8)
        for key in ("run", "save", "sellerRun", "sellerSave", "windowRun"):
            self.assertIn(f'id="{key}"', html)
            self.assertRegex(html, f'id="{key}"[^>]* disabled>')
        code = (page.TOOLS / "twin_ui.js").read_text()
        for forbidden in (
            "innerHTML",
            "localStorage",
            "sessionStorage",
            "indexedDB",
            "XMLHttpRequest",
            "fetch(",
            "sendBeacon",
            "document.cookie",
            "console.",
            ".name",
        ):
            self.assertNotIn(forbidden, code)
        for text in (
            "기본 시장",
            "재고 위치 한 곳",
            "순서를 확인",
            "비교가를 올려",
            "고객·주문 정보",
            "알림을 보내거나 매장을 변경하지",
        ):
            self.assertIn(text, html)

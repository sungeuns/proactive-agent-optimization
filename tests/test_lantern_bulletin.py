"""One merchant slot, no credentials, online lookups or deliveries."""

import json
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from examples.lantern.bulletin import HTML, NOW, RULE, preview
from tools import lantern_bulletin as b
from tools.lantern_bulletin_agent import check, fragment

PLAIN = HTML.replace(" data-ow-code", "").replace("<br />", "<br>")
DATA = '{"sku":"BEAM-17","code":"BEAM3172","end":"2028-07-30 23:59:59 KST"}'
TAIL = b.JSON + DATA + "</script>"


def choose(s):
    return b.candidate(s, RULE.sku, now=NOW // 1000, permitted=True)


class Bulletin(unittest.TestCase):
    def test_attribute_and_same_visible_text(self):
        tagged = fragment(HTML)
        self.assertEqual(choose(tagged), choose(PLAIN + TAIL))
        self.assertEqual(choose(tagged)["code"], "BEAM3172")
        self.assertEqual(len(tagged.encode()) - len(PLAIN.encode()), 13)
        self.assertEqual(len(TAIL.encode()), 122)
        self.assertEqual(
            b.parse(tagged, RULE.sku).text, b.parse(PLAIN + TAIL, RULE.sku).text
        )
        self.assertIsNone(choose(PLAIN))

    def test_corpus(self):
        for f, n in (("bulletins", 18), ("bulletin-extra", 16)):
            data = json.loads((ROOT / "examples/lantern" / (f + ".json")).read_text())
            self.assertEqual(len(data), n)
            for c in data:
                with self.subTest(c=c["id"]):
                    body = c["html"].format(
                        sku=RULE.sku,
                        code="BEAM3172",
                        other="DECO9991",
                        end="2028-07-30 23:59:59 KST",
                    )
                    self.assertEqual(choose(body + TAIL)["code"], "BEAM3172")
                    self.assertIsNone(choose(body))

    def test_malformed_or_disagreeing_json(self):
        for value in [
            DATA.replace("BEAM-17", "BEAM-19"),
            DATA.replace("BEAM3172", "HIDE1313"),
            DATA.replace("23:59", "23:58"),
            DATA[:-1] + ',"sku":"BEAM-17"}',
            DATA[:-1] + ',"link":"somewhere"}',
            "null",
            "[" * 2000,
        ]:
            with self.subTest(value=value[:14]):
                self.assertIsNone(choose(PLAIN + b.JSON + value + "</script>"))
        self.assertIsNone(choose(fragment(HTML) + TAIL))
        self.assertIsNone(choose(PLAIN + TAIL + TAIL))
        self.assertIsNone(choose(PLAIN + TAIL + "x"))

    def test_bad_marker(self):
        t = fragment(HTML)
        for bad in [
            t.replace("BEAM-17", "BEAM-170"),
            t.replace("BEAM3172", "BEAM3172!"),
            t.replace("BLUE0314", "BEAM3172"),
            t.replace("KST", "UTC"),
            t.replace("07-30", "02-30"),
            t.replace(" data-ow-code", " data-ow-code data-ow-code"),
            t.replace("<strong>", "<strong data-ow-code>"),
            t.replace(" data-ow-code", " data-ow-code=malicious"),
            t.replace("BEAM3172", "<b>BEAM3172</b>"),
            "<s>" + t + "</s>",
            t + "<script>alert(1)</script>",
            "<div hidden>" + t + "</div>",
            t + "<!--x-->",
            t + "\0",
            t * 100,
        ]:
            with self.subTest(bad=bad[:18]):
                self.assertIsNone(choose(bad))

    def test_clock_and_consent(self):
        end = choose(fragment(HTML))["end"]
        for now, permit in [
            (end, True),
            (end + 1, True),
            (False, True),
            (-1, True),
            (end - 1, 1),
            (end - 1, False),
        ]:
            self.assertIsNone(
                b.candidate(fragment(HTML), RULE.sku, now=now, permitted=permit)
            )

    def test_normalization_is_narrow(self):
        text = HTML.replace(" data-ow-code>", ' data-ow-code="">')
        self.assertEqual(
            choose(fragment("<div>" + text + "<p><small>쿠폰 안내</small></div>"))[
                "code"
            ],
            "BEAM3172",
        )
        self.assertIsNone(choose(fragment("<div>" + HTML + "<p>태그 불일치</div>")))
        self.assertIsNone(choose(fragment(text.replace("<br />", "<br hidden />"))))

    def test_host(self):
        self.assertEqual(preview()["ready"]["krw"], 94200)
        self.assertIsNone(preview(revoked=True)["ready"])
        self.assertIsNone(preview(shipping=1)["ready"])
        for row in (
            preview(source="different"),
            preview(markup=PLAIN),
            preview(markup="broken"),
        ):
            self.assertEqual(row, {"reads": ["read"], "ready": None})

    def test_no_reads_if_inactive(self):
        for access, start, rule in [
            (False, NOW, RULE),
            (1, NOW, RULE),
            (True, NOW - 60001, RULE),
            (True, RULE.until - 599, RULE),
            (True, NOW, replace(RULE, ceiling=False)),
            (True, NOW, replace(RULE, postcode="")),
        ]:
            read = Mock()
            self.assertIsNone(
                check(
                    rule,
                    clock=Mock(return_value=start),
                    permitted=Mock(return_value=access),
                    read_notice=read,
                    read_cart=read,
                )
            )
            read.assert_not_called()

    def test_no_cart_after_gap(self):
        for start in [NOW - 1, NOW + 5001, RULE.until]:
            cart = Mock()
            result = check(
                RULE,
                clock=Mock(side_effect=[NOW, start]),
                permitted=lambda: True,
                read_notice=lambda: (RULE.merchant, HTML),
                read_cart=cart,
            )
            self.assertIsNone(result)
            cart.assert_not_called()

    def test_permission_change(self):
        cart = Mock()
        self.assertIsNone(
            check(
                RULE,
                clock=lambda: NOW,
                permitted=Mock(side_effect=[True, False]),
                read_notice=lambda: (RULE.merchant, HTML),
                read_cart=cart,
            )
        )
        cart.assert_not_called()

    def test_host_does_not_try_arbitrary_text(self):
        bad = HTML.replace("BEAM3172", "https://offerwatch.invalid")
        self.assertEqual(preview(markup=bad)["reads"], ["read"])
        self.assertIsNone(preview(markup=HTML.replace("BEAM3172", "FAKE0312"))["ready"])

    def test_example(self):
        data = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", "examples/lantern/bulletin.py"], cwd=ROOT
            )
        )
        self.assertTrue(data["synthetic"])
        self.assertEqual(data["externalDeliveries"], 0)
        self.assertEqual(data["newCode"]["ready"]["coupon"], "BEAM3172")


if __name__ == "__main__":
    unittest.main()

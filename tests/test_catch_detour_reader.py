"""Offline product history, including the one-row and two-row comparison."""

import json
import subprocess
import sys
from pathlib import Path
from unittest import TestCase

from tools import offerwatch_catch_detour as reader

SKU = "SKU0000"
SCOPE = "KR-63122-1-KRW"
FIRST = [10000, 60000, 95000, 4000]
HIGH = [12000, 60000, 95000, 7000]
LOW = [14000, 60000, 95000, 4000]
PRICE = (
    '<ins aria-hidden="true"><span class="woocommerce-Price-amount amount">'
    "<bdi>95,000<span>&#8361;</span></bdi></span></ins>"
    '<span class="screen-reader-text">Current price is: 95,000&#8361;.</span>'
)
HTML = (
    PRICE + '<table data-offerwatch="1"><caption>SKU0000 · KR-63122-1-KRW</caption>'
    "<thead><tr><th>구분</th><th>저장 ms</th><th>종료 ms</th><th>상품가</th>"
    "<th>배송비</th><th>총액</th></tr></thead><tbody>"
    "<tr><th>직전</th><td>12000</td><td>60000</td><td>95000</td><td>7000</td><td>102000</td></tr>"
    "<tr><th>현재</th><td>14000</td><td>60000</td><td>95000</td><td>4000</td><td>99000</td></tr>"
    "</tbody></table>"
)


def block(*rows):
    return {"v": 1, "scope": SCOPE, "sku": SKU, "rows": list(rows)}


def product(*rows):
    return {
        "sku": SKU,
        "is_in_stock": True,
        "is_purchasable": True,
        "prices": {"currency_code": "KRW", "currency_minor_unit": 0, "price": "95000"},
        "extensions": {"offerwatch-detour": block(*rows)},
    }


def wire(obj):
    return json.dumps(obj, separators=(",", ":")).encode()


class Reader(TestCase):
    def test_fee_only_reentry_requires_an_observed_high(self):
        for mode, pair, single in (
            ("feed", wire(block(HIGH, LOW)), wire(block(LOW))),
            ("api", wire(product(HIGH, LOW)), wire(product(LOW))),
            ("html", HTML.encode(), reader.table(SKU, [LOW]).encode()),
        ):
            with self.subTest(mode=mode):
                self.assertEqual(reader.decode(pair, mode, SKU, 14000), [HIGH, LOW])
                for earlier, raw, totals, current, history in (
                    (FIRST, pair, [99000, 102000, 99000], False, True),
                    (FIRST, single, [99000, 99000], False, False),
                    (HIGH, single, [102000, 99000], True, True),
                    (HIGH, pair, [102000, 99000], True, True),
                    (LOW, single, [99000], False, False),
                ):
                    self.assertEqual(
                        reader.compare(SKU, 100000, 14000, earlier, raw, mode),
                        {
                            "totals": totals,
                            "current_only": current,
                            "with_history": history,
                            "newer": earlier != LOW,
                            "shown": False,
                            "ordered": False,
                        },
                    )

    def test_exact_threshold_and_no_false_crossing(self):
        for cap, expected in (
            (98999, False),
            (99000, True),
            (101999, True),
            (102000, False),
        ):
            result = reader.compare(
                SKU, cap, 15000, FIRST, wire(block(HIGH, LOW)), "feed"
            )
            self.assertEqual(result["with_history"], expected)
        flat = [12000, 60000, 96000, 4000]
        result = reader.compare(
            SKU, 100000, 15000, FIRST, wire(block(flat, LOW)), "feed"
        )
        self.assertFalse(result["with_history"])

    def test_merge_accepts_exact_overlap_only(self):
        prior = [FIRST, HIGH]
        self.assertEqual(reader.merge(prior, [HIGH, LOW]), [FIRST, HIGH, LOW])
        self.assertEqual(reader.merge(prior, [FIRST, HIGH]), prior)
        self.assertEqual(prior, [FIRST, HIGH])
        for received in (
            [FIRST],
            [[11000, 60000, 95000, 4000], LOW],
            [[12001, 60000, 95000, 7000], LOW],
            [[12000, 60000, 98000, 4000], LOW],
            [[12000, 60001, 95000, 7000]],
        ):
            with self.subTest(received=received), self.assertRaises(ValueError):
                reader.merge(prior, received)

    def test_observation_clock_and_shape(self):
        raw = wire(block(LOW))
        self.assertEqual(reader.decode(raw, "feed", SKU, 59999), [LOW])
        for now in (13999, 60000, 60001, 14000.0, True):
            with self.subTest(now=now), self.assertRaises(ValueError):
                reader.decode(raw, "feed", SKU, now)
        for rows in (
            [],
            [FIRST, HIGH, LOW],
            [LOW, LOW],
            [LOW, HIGH],
            [HIGH, [12999, 60000, 95000, 4000]],
            [[12000, 12000, 95000, 4000], LOW],
            [LOW[:-1]],
            [[14000, 60000, True, 4000]],
            [[14000, 60000, 0, 4000]],
            [[14000, 60000, 95000, -1]],
            [[14000, 60000, 10**12 - 1, 1]],
        ):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                reader.decode(wire(block(*rows)), "feed", SKU, 15000)

    def test_api_reconciles_product_and_extension(self):
        for section, field, value in (
            (None, "is_in_stock", False),
            (None, "is_in_stock", 1),
            (None, "is_purchasable", False),
            (None, "sku", "OTHER"),
            ("prices", "price", "99000"),
            ("prices", "price", 95000),
            ("prices", "currency_code", "USD"),
            ("prices", "currency_minor_unit", False),
            ("prices", "currency_minor_unit", 2),
            ("block", "scope", "KR-OTHER"),
            ("block", "sku", "OTHER"),
            ("block", "v", True),
            ("block", "notify", True),
        ):
            obj = product(HIGH, LOW)
            target = {
                None: obj,
                "prices": obj["prices"],
                "block": obj["extensions"][reader.KEY],
            }[section]
            target[field] = value
            with (
                self.subTest(section=section, field=field, value=value),
                self.assertRaises(ValueError),
            ):
                reader.decode(wire(obj), "api", SKU, 15000)

    def test_html_recomputes_both_totals_and_checks_visible_price(self):
        for altered in (
            HTML + HTML,
            HTML + "<script></script>",
            HTML.replace("SKU0000", "OTHER"),
            HTML.replace(SCOPE, "KR-OTHER"),
            HTML.replace("직전", "현재"),
            HTML.replace("102000", "101999"),
            HTML.replace("99000", "99001"),
            HTML.replace(">95,000", ">95,001"),
            HTML.replace("is: 95,000", "is: 95,001"),
        ):
            with self.subTest(body=altered), self.assertRaises(ValueError):
                reader.decode(altered.encode(), "html", SKU, 15000)

    def test_duplicate_keys_nonfinite_and_oversized_input(self):
        raw = wire(product(LOW))
        for body in (
            raw.replace(b'"sku":', b'"sku":"OTHER","sku":'),
            raw.replace(b'"v":1', b'"v":2,"v":1'),
            raw.replace(b'"v":1', b'"v":NaN'),
            raw + b" " * reader.LIMIT,
            b"",
            b"\xff",
        ):
            with self.assertRaises(ValueError):
                reader.decode(body, "api", SKU, 15000)


class OfflineCLI(TestCase):
    def invoke(self, mode, payload, code):
        # An attempted connection, lookup or external program is a test failure
        # even if the reader catches and suppresses the underlying exception.
        driver = """
import runpy, sys
def audit(event, args):
    if event.startswith("socket.") or event in ("subprocess.Popen", "os.system"):
        raise AssertionError(event)
sys.addaudithook(audit)
sys.argv.pop(0)
runpy.run_path(sys.argv[0], run_name="__main__")
"""
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-S",
                "-c",
                driver,
                Path(reader.__file__),
                mode,
            ],
            input=payload,
            capture_output=True,
            timeout=5,
            check=False,
        )
        self.assertEqual((result.returncode, result.stderr), (code, b""))
        return json.loads(result.stdout)

    def test_input_only_and_fail_closed(self):
        args = {"sku": SKU, "cap": 100000, "now": 15000, "earlier": FIRST}
        obj = product(HIGH, LOW)
        obj["permalink"] = "https://store.invalid/"
        for mode, value in (("api", obj), ("html", HTML), ("feed", block(HIGH, LOW))):
            result = self.invoke(mode, wire(args | {"product": value}), 0)
            self.assertTrue(result["with_history"])
            self.assertFalse(result["shown"] or result["ordered"])
        raw = wire(args | {"product": obj})
        for mode, data in (
            ("url", raw),
            ("api", b"{}"),
            ("api", b"\xff"),
            ("api", raw + b" " * reader.LIMIT),
            ("api", raw.replace(b'"cap":', b'"cap":0,"cap":')),
            ("api", wire(args | {"product": {"sku": SKU}})),
            ("html", wire(args | {"product": "https://store.invalid/"})),
            ("feed", wire(args | {"product": block(FIRST), "earlier": HIGH})),
        ):
            with self.subTest(mode=mode, size=len(data)):
                self.assertEqual(
                    self.invoke(mode, data, 2),
                    {"status": "hold", "shown": False, "ordered": False},
                )

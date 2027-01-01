"""One malformed or conditional price holds the entire publication."""

import csv
import io
import json
import unittest

from tools import lantern_latch_pulse_csv as feed

STAMP = "2026-01-01T00:00:00Z"
GOOD = {
    "id": "A.1_b-0",
    "price": "95000 KRW",
    "shipping": "KR:::4000 KRW",
    "availability": "in_stock",
    "observed_at": STAMP,
}


def sheet(*rows, sep=","):
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=rows[0], delimiter=sep)
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode()


class Export(unittest.TestCase):
    def reject(self, *inputs):
        for i, raw in enumerate(inputs):
            with self.subTest(i=i), self.assertRaises(ValueError):
                feed.read(raw)

    def test_utf8_quotes_and_instant_equivalence(self):
        a = GOOD | {"title": '첫째, "인용"\r\n둘째', "brand": '예시,"브랜드"'}
        b = a | {
            "id": "B",
            "observed_at": "2026-01-01T09:00:00.000000000+0900",
            "shipping": "KR:::0.0 KRW",
            "price": "1.00 KRW",
            "availability": "In Stock",
        }
        ref = feed.read(sheet(a, b))
        self.assertEqual(ref["at"], 1767225600000)
        self.assertEqual(ref["items"]["B"][:2], [1, 0])
        self.assertEqual(ref["items"][a["id"]][:2], [95000, 4000])
        self.assertEqual(json.loads(ref["items"][a["id"]][2])[3], a["brand"])
        self.assertEqual(feed.read(b"\xef\xbb\xbf" + sheet(b, a, sep="\t")), ref)
        self.assertEqual(feed.read(sheet(a, b).removesuffix(b"\r\n")), ref)

    def test_identity_tracks_scope_but_excludes_copy_and_price(self):
        def key(data):
            return feed.read(sheet(data))["items"][GOOD["id"]][2]

        row = GOOD | {"brand": "Alpha", "color": "blue"}
        other = {"title": "이름", "price": "1 KRW", "shipping": "KR:::0 KRW"}
        self.assertEqual(key(row), key(dict(reversed((row | other).items()))))
        for name in feed.IDENTITY:
            v = {"target_country": "KR", "channel": "online"}.get(name, "other")
            self.assertNotEqual(key(row), key(row | {name: v}))

    def test_sale_start_inclusive_end_ambiguous_and_multiple_zones(self):
        row = GOOD | {
            "sale_price": "80000 KRW",
            "sale_price_effective_date": STAMP + "/2026-01-01T10:00+09:00",
        }
        for at, expected in (
            ("2025-12-31T23:59:59Z", 95000),
            (STAMP, 80000),
            ("2026-01-01T00:59:59+00:00", 80000),
            ("2026-01-01T01:00:01Z", 95000),
        ):
            result = feed.read(sheet(row | {"observed_at": at}))
            self.assertEqual(result["items"][row["id"]][:2], [expected, 4000])
        self.reject(
            sheet(row | {"observed_at": "2026-01-01T01:00Z"}),
            sheet(row | {"sale_price": ""}),
            sheet(row | {"sale_price_effective_date": STAMP + "/" + STAMP}),
            sheet(row | {"sale_price_effective_date": STAMP + "//"}),
        )
        del row["sale_price_effective_date"]
        del row["shipping"]
        row["shipping(country:price)"] = "KR:500 KRW"
        self.assertEqual(feed.read(sheet(row))["items"][row["id"]][:2], [80000, 500])

    def test_dates_must_be_exact_unambiguous_instants(self):
        for date in (
            "",
            "2026-01-01",
            "2026-01-01T00:00",
            "2026-02-29T00:00Z",
            "2026-01-01T00:00:00.001Z",
            "2026-01-01T00:00.0Z",
            "2026-01-01T24:00Z",
            "2026-01-01T00:00:60Z",
            "2026-01-01T00:00-0000",
            "2026-01-01T00:00+14:01",
            "2026-01-01T00:00-0060",
            STAMP + " ",
        ):
            with self.subTest(date=date):
                self.reject(sheet(GOOD | {"observed_at": date}))
        self.reject(sheet(GOOD, GOOD | {"id": "B", "observed_at": "2026-01-01T00:01Z"}))

    def test_never_return_a_valid_subset(self):
        cases = {
            "id": [
                "",
                "a.1_b-0",
                "A.1_b-0",
                "a" * 51,
                "x/y",
                "=SUM()",
                " A",
                "A\u200b",
            ],
            "price": [
                "1 USD",
                "1,000 KRW",
                "1.01 KRW",
                " 1 KRW",
                "0 KRW",
                "2e3 KRW",
                "1 KRW\n",
                "01 KRW",
                "999999996000 KRW",
            ],
            "sale_price": ["0 KRW", "-1 KRW", "95000 KRW", "96000 KRW"],
            "availability": ["out_of_stock", "preorder", "in_stock ", "ın_stock"],
            "shipping": [
                "",
                "KR:::0 KRW,KR:::4000 KRW",
                "US:::0 KRW",
                "KR:Jeju:air:100 KRW",
                "KR:::0 KRW ",
                "KR:0 KRW",
            ],
            "target_country": ["US", "KR "],
            "channel": ["offline"],
            "shipping_label": ["premium"],
            "custom_condition": ["0"],
            "brand": [" padded", "bad\x7f"],
        }
        for k, values in cases.items():
            first = GOOD if k in GOOD else GOOD | {k: ""}
            with self.subTest(key=k):
                self.reject(*(sheet(first, first | {"id": "B", k: v}) for v in values))
        for key in GOOD:
            row = GOOD.copy()
            del row[key]
            self.reject(sheet(row))

    def test_header_shape_encoding_and_quoting(self):
        raw = sheet(GOOD)
        header, body = raw.split(b"\r\n", 1)
        self.reject(
            None,
            "",
            b"",
            b"\xef\xbb\xbf",
            b"\xff" + raw,
            header,
            raw + b"\r\n",
            raw.replace(b"id,", b"ID,"),
            raw.replace(b"price,", b"price ,"),
            raw.replace(b"price,", b"id,"),
            raw.replace(b"price,", b"price,\t"),
            raw.replace(b"KRW,", b'KRW",'),
            header + b"\n" + body + b",",
            raw + b'"',
            sheet(GOOD | {"shipping(country:price)": ""}),
            sheet(GOOD | {"shipping(country:region:price)": ""}),
            sheet(GOOD | {"title": "bad\0"}),
            sheet(GOOD | {"title": "\ufffd"}),
            sheet(GOOD | {"title": "hi"}).replace(b"hi", b'he"llo'),
            sheet(GOOD | {"title": "hi"}).replace(b"hi", b'"hi" '),
            sheet(GOOD | {f"pad{i}": "" for i in range(508)}),
        )

    def test_inclusive_file_and_row_limits(self):
        record = sheet(GOOD | {"description": ""})
        fit = record[:-2] + b"x" * (feed.LIMIT - len(record)) + b"\r\n"
        self.assertEqual(feed.read(fit), feed.read(sheet(GOOD)))
        rows = [GOOD | {"id": str(i)} for i in range(2001)]
        self.assertEqual(len(feed.read(sheet(*rows[:2000]))["items"]), 2000)
        self.reject(fit + b"\n", sheet(*rows))

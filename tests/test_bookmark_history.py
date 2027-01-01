import unittest
from decimal import Decimal

from optional import bookmark_history as b


def row(
    sku,
    price,
    stock=True,
    currency=b"USD",
    url=b"https://shop.test/a?q=1",
    number=b"10",
):
    address = b.address(url)
    return b.Record(
        address[0], address, address, sku, number, currency, Decimal(price), stock
    )


class BookmarkHistory(unittest.TestCase):
    def test_replay_summary(self):
        d = b.load()
        self.assertEqual((d["sample"]["pages"], d["sample"]["links"]), (47605, 128576))
        for subset, field, rows, low10, wrong in (
            ("page", "page", 25787, 8578, 310),
            ("page", "origin_sku", 25787, 67, 11),
            ("link", "link_path", 23028, 51, 89),
            ("link", "link", 23028, 0, 2),
            ("link", "link_sku", 23028, 0, 0),
            ("both", "link_number_sku", 4093, 0, 0),
        ):
            counts = d["all"][subset]["keys"][field]
            self.assertEqual(
                (counts["rows"], counts["lower10"], counts["wrong_stock"]),
                (rows, low10, wrong),
            )
        self.assertEqual(d["siblings"]["active"], 1235)
        self.assertEqual(d["siblings"]["other_sku10"], 497)
        self.assertEqual(d["concentration"]["groups"], 10)
        self.assertEqual(d["concentration"]["remaining"]["other_sku10"], 153)
        d["all"]["link"]["keys"]["link_sku"]["lower10"] = True
        with self.assertRaises(ValueError):
            b.check(d)

    def test_cheapest_active_by_currency(self):
        rows = [
            row(b"a", "100"),
            row(b"a", "80"),
            row(b"b", "90"),
            row(b"c", "10", False),
            row(b"d", "1", currency=b"EUR"),
        ]
        table = b.compare(rows, ("page", "page_sku"))
        for key, strict in [("page", False), ("page_sku", True)]:

            def eligible(target, other, strict=strict):
                return (
                    other.active
                    and other.currency == target.currency
                    and (not strict or other.sku == target.sku)
                )

            counted = table[key]
            for cut in (5, 10, 20):
                expected = sum(
                    t.active
                    and any(
                        eligible(t, r) and r.price * 100 <= t.price * (100 - cut)
                        for r in rows
                    )
                    for t in rows
                )
                self.assertEqual(counted[f"lower{cut}"], expected)
            self.assertEqual(counted["other_sku10"], 0 if strict else 2)
            self.assertEqual(counted["wrong_stock"], 0 if strict else 1)
        self.assertEqual(b.report([[rows[0], rows[2]]])["other_sku10"], 1)
        self.assertFalse(b.sibling_rows(rows[:3]))
        self.assertEqual(len(b.sibling_rows([rows[0], rows[2], rows[2]])), 2)

    def test_merchant_scope_and_query(self):
        self.assertEqual(
            b.address(b"https://Shop.test:443/a"), b.address(b"https://shop.test/a")
        )
        for address in [
            b"/a",
            b"https://u@shop.test",
            b"https://shop.test:bad",
            b"javascript:a",
        ]:
            self.assertIsNone(b.address(address))
        rows = [
            row(b"a", "100"),
            row(b"a", "90", url=b"https://shop.test/a?q=2"),
            row(b"a", "60", url=b"https://shop.test:8443/a?q=2"),
        ]
        table = b.assess(rows)["both"]["keys"]
        self.assertEqual(
            [
                table[k]["lower10"]
                for k in ("sku", "origin_sku", "link_path", "link", "link_number_sku")
            ],
            [2, 1, 1, 0, 0],
        )

    def test_strict_typed_graph(self):
        props = {v: k for k, v in b.PREDICATES.items()}

        def graph(price=b'"12"', sku=b'"aa"'):
            p, o = b"_:1", b"_:2"
            g = b"<https://shop.test/item>"
            edges = [
                (p, b.source.TYPE, b"<https://schema.org/Product>"),
                (o, b.source.TYPE, b"<http://schema.org/Offer>"),
                (p, props["offers"], o),
                (p, props["sku"], b'"aa"'),
                (p, props["productID"], b'"101"'),
                (o, props["sku"], sku),
                (o, props["url"], b"<https://other.test/item>"),
                (o, props["price"], price),
                (o, props["priceCurrency"], b'"USD"'),
                (o, props["availability"], b"<https://schema.org/InStock>"),
            ]
            return b.page(g, [(g, *e) for e in edges])

        stats, records, _ = graph()
        self.assertEqual(stats["external"], 1)
        (record,) = records
        self.assertIsNone(record.link)
        self.assertEqual(record.number, b"101")
        stats, records, _ = graph(sku=b'"bb"')
        self.assertEqual(stats["disagree"], 1)
        self.assertFalse(records)
        for price in (b'"NaN"', b'"0"', b'"12,4"', b'"12.3456789"'):
            self.assertFalse(graph(price)[1])

    def test_stock_and_price_must_be_unique(self):
        fields = {
            "price": {b'"100.01"'},
            "priceCurrency": {b'"EUR"'},
            "availability": {b"<http://schema.org/OutOfStock>"},
        }
        self.assertEqual(b.declarations(fields), (Decimal("100.01"), b"EUR", False))
        for field, other in (
            ("price", b'"100"'),
            ("priceCurrency", b'"GBP"'),
            ("availability", b"<http://schema.org/InStock>"),
        ):
            self.assertIsNone(b.declarations({**fields, field: set()}))
            self.assertIsNone(
                b.declarations({**fields, field: fields[field] | {other}})
            )

    def test_exclusions_do_not_create_matched_keys(self):
        target = row(b"aa", "10")
        records = [
            target,
            target._replace(link=None),
            target._replace(number=None),
            target._replace(link=None, number=None),
        ]
        tables = b.assess(records)
        for subset, n in (("page", 4), ("link", 2), ("number", 2), ("both", 1)):
            self.assertEqual({c["rows"] for c in tables[subset]["keys"].values()}, {n})
        self.assertEqual(b.concentration([[target, row(b"bb", "10")]])["groups"], 0)

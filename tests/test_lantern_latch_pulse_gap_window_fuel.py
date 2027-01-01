import unittest
from xml.etree import ElementTree

from optional import lantern_latch_pulse_gap_window_fuel as fuel


def quote(t="2025-04-07T00:00:00", value="1.500"):
    return f'<prix id="2" nom="SP95" maj="{t}" valeur="{value}"/>'


def station(body):
    return ElementTree.fromstring(f'<pdv><horaires automate-24-24="1"/>{body}</pdv>')


def counts():
    return dict.fromkeys((*fuel.field.SUPPORT, "missing"), 0)


class WindowFuel(unittest.TestCase):
    def test_only_sp95_and_its_outages(self):
        unrelated = '<prix id="1" nom="Gazole" maj="2025-04-07T00:00:00" valeur="1.999"/><rupture id="5" debut="2025-05-01T00:00:00"/>'
        ordinary = station(quote() + quote() + unrelated)
        t, p = fuel.select(ordinary, "2025", counts())
        self.assertEqual((t, p), ([fuel.field.base.ENROLL], [1500]))
        self.assertIsNone(fuel.trace(station(unrelated)))
        with self.assertRaises(ValueError):
            fuel.trace(station(quote().replace("SP95", "E10")))
        with self.assertRaises(ValueError):
            fuel.trace(station(quote() + quote(value="1.499")))

    def test_same_closure_and_outage_clock_as_reference(self):
        body = (
            quote()
            + '<rupture id="2" debut="2025-04-08T00:00:00" fin="2025-04-10T00:00:00"/>'
            + '<fermeture debut="2025-04-09T00:00:00" fin="2025-04-11T00:00:00"/>'
            + quote("2025-04-10T06:00:00", "1.440")
        )
        reference = station(body.replace('id="2"', 'id="1"').replace("SP95", "Gazole"))
        trace = fuel.trace(station(body))
        self.assertEqual(trace, fuel.source.trace(reference))
        self.assertEqual(trace[2], [1500, None, 1440])
        s = counts()
        self.assertIsNone(fuel.select(station(body), "2025", s))
        self.assertEqual(s["interrupted"], 1)

    def test_date_alignment_and_integer_archive(self):
        for y, price in (
            ("2018", "1529"),
            ("2021", "1529"),
            ("2022", "1.529"),
            ("2025", "1.529"),
        ):
            t, p = fuel.select(
                station(quote(y + "-03-31T00:00:00", price)), y, counts()
            )
            self.assertEqual(t, [fuel.field.base.ENROLL - fuel.source.WEEK])
            self.assertEqual(p, [1529])
            self.assertIsNone(
                fuel.select(station(quote(y + "-03-30T23:59:59", price)), y, counts())
            )

    def test_missing_invalid_and_automatic_support(self):
        s = counts()
        for record in (
            station(""),
            station(quote() + quote(value="1.499")),
            ElementTree.fromstring("<pdv/>"),
        ):
            self.assertIsNone(fuel.select(record, "2025", s))
        self.assertEqual(
            (s["stations"], s["automatic"], s["invalid"], s["missing"]), (3, 2, 1, 1)
        )

    def test_pooled_threshold_is_not_an_annual_guarantee(self):
        doc = fuel.read()
        passing = []
        for year in sorted(fuel.YEARS):
            r = fuel.totals(doc, (year,))
            if r["widths"]["10"]["hourly_100x"]:
                passing.append(year)
        self.assertEqual(passing, ["2020", "2021", "2024", "2025"])
        self.assertFalse(fuel.totals(doc, ("2018",))["widths"]["10"]["hourly_10x"])
        self.assertFalse(fuel.totals(doc, fuel.MAIN)["widths"]["10"]["hourly_100x"])
        r = fuel.totals(doc)
        d = r["widths"]["10"]
        self.assertEqual((r["strict"], r["target"], r["active"]), (7268, 7345, 7133))
        self.assertTrue(d["hourly_100x"])
        self.assertGreater(100 * d["with_origin"], r["hourly"])
        self.assertGreater(100 * d["busy"], r["busy_hourly"])

    def test_pinned_support_and_delivery_accounting(self):
        doc = fuel.read()
        self.assertEqual(doc["fuel"], "SP95")
        self.assertEqual(len(doc["panels"]), 8)
        for y, s in doc["support"].items():
            self.assertGreater(s["selected"], 0)
            row = fuel.topics.totals(doc, (y,))
            self.assertEqual(row["item_weeks"], 20 * s["selected"])
            self.assertEqual(row["hourly"], 169 * (row["weeks"] + row["item_weeks"]))
            for b in row["widths"].values():
                self.assertEqual(
                    b["full"], row["source"] + row["item_weeks"] + b["deliveries"]
                )
                self.assertEqual(b["busy"], row["active"] + b["active_deliveries"])
                self.assertEqual(
                    b["selective"],
                    169 * row["weeks"] + row["item_weeks"] + b["filtered"],
                )
                for n in (10, 100):
                    self.assertEqual(
                        b[f"hourly_{n}x"],
                        row["target"] > 0
                        and 100 * row["strict"] >= 95 * row["target"]
                        and n * b["full"] <= row["hourly"],
                    )
        total = fuel.totals(doc)
        self.assertEqual(total["comparisons"], 5 * total["items"])

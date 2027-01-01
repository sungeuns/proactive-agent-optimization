"""Offline checks. Never start PHP, a web service, or a database."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo

from optional import catch_renew_connect_native as subject
from optional import catch_renew_connect_native_live as lab


class NativeConnectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads(subject.RAW.read_bytes())
        cls.ny = cls.raw["stores"][-1]["sets"]
        cls.zone = ZoneInfo("America/New_York")
        cls.output = subject.verify()

    def test_published_merchant_sample_round_trip(self):
        from tools import offerwatch_renew_connect

        raw = (subject.SAMPLES / "native-seoul.json").read_bytes()
        products = offerwatch_renew_connect.feed(raw)
        store = self.raw["stores"][0]
        self.assertEqual(len(products), 10)
        for pid, (_, start, stop, _) in zip(
            store["ids"], lab.fixed("old"), strict=True
        ):
            self.assertEqual(
                products[f"gla_{pid}"], (120000, 90000, start, stop, "in_stock", 0)
            )

    def test_actual_native_output(self):
        evidence = self.output["evidence"]
        self.assertEqual(evidence["price_rows_checked"], 180)
        self.assertEqual(evidence["complete"], 171)
        self.assertEqual(evidence["five_seconds"], 165)
        self.assertEqual(evidence["stale_pair_undetectable"], 10)
        self.assertEqual(evidence["aligned_inclusive_price_rows"], 330)
        self.assertEqual(evidence["agreed_complete"], 171)
        self.assertEqual(evidence["ambiguous_with_zone"], 38)
        self.assertEqual(evidence["same_mapped_despite_missing_endpoint"], 5)
        self.assertEqual(evidence["imputed_end_hours_25"], 1)

    def test_one_digit_hour_and_repeated_hour(self):
        raw = "2032-11-07 1:12:03"
        self.assertEqual(
            subject.local_time(raw, self.zone), {lab.FOLD, lab.FOLD + 3600}
        )
        self.assertEqual(
            subject.local_time("2032-11-07 5:12:03", ZoneInfo("UTC")), {lab.FOLD}
        )
        self.assertEqual(subject.local_time("2032-03-14 2:17:52", self.zone), set())

    def test_freshness_cannot_be_inferred_from_cells(self):
        old = self.ny["old"]
        moved = self.ny["move"]
        self.assertEqual(old["csv"], moved["csv"])
        for i, row in enumerate(subject.csv_rows(moved)):
            stale = subject.pair(row, old["gla"][i], self.zone)
            fresh = subject.pair(row, moved["gla"][i], self.zone)
            self.assertEqual(fresh[1] - stale[1], 3600)

    def test_absent_endpoints_are_never_inferred(self):
        s = self.ny["open"]
        rows = subject.csv_rows(s)
        for i in (0, 1):
            self.assertIsNone(subject.pair(rows[i], s["gla"][i], self.zone))

    def test_join_must_match_identity_stock_price_and_zone(self):
        s = self.ny["old"]
        row = subject.csv_rows(s)[0]
        g = s["gla"][0]
        for field, value in [
            ("ID", "11"),
            ("In stock?", "0"),
            ("Sale price", "95000"),
            ("Date sale price starts", "2032-11-07 1:12:04"),
        ]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                subject.pair({**row, field: value}, g, self.zone)
        with self.assertRaises(ValueError):
            subject.pair(row, g, ZoneInfo("UTC"))
        bad = copy.deepcopy(g)
        bad["productAttributes"]["salePriceEffectiveDate"]["startTime"] = (
            "2032-11-07T01:12:03"
        )
        with self.assertRaises(ValueError):
            subject.pair(row, bad, self.zone)

    def test_replay_preserves_good_control_and_deadline(self):
        r = self.output["replay"]
        self.assertEqual(r["revised_once"]["hits"], 21)
        self.assertEqual(r["revised_once"]["first_second"], 21)
        self.assertEqual(r["revised_once"]["list_reads"], 6)
        self.assertEqual(r["initial_once"]["hits"], 18)
        self.assertEqual(r["initial_blind"]["invalid"], 12)
        self.assertEqual(r["initial_retry"]["stale_terms"], 6)
        self.assertEqual(r["actions"]["hits"], 18)
        self.assertEqual(r["poll_9_5"]["invalid"], 18)
        self.assertTrue(all(r[f"poll_5_{phase}"]["hits"] == 21 for phase in range(5)))
        both = [p for p in r if p.startswith("pair_") and r[p]["first_second"] == 21]
        self.assertEqual(both, ["pair_0_4"])

    def test_sparse_unannounced_change(self):
        s = self.output["sparse"]
        self.assertEqual(s["list_reads"], 6)
        self.assertEqual(s["eligible"], 15)
        self.assertEqual(s["aligned_inclusive_price_rows"], 60)
        self.assertEqual(s["confirmed_in_first_second"], 12)
        self.assertEqual(s["rejected_on_live_check"], 9)
        self.assertEqual(s["new_without_known_deadline"], 3)
        self.assertTrue(all(0 <= lag < 1000 for lag in s["list_finish_lags_ms"]))

    def test_evidence_is_checked_even_when_raw_pin_is_bypassed(self):
        for key in ("sources", "actions", "late", "source"):
            raw = copy.deepcopy(self.raw)
            store = raw["stores"][0]
            if key == "sources":
                raw["sources"].clear()
            if key == "actions":
                store["visits"][1]["actions"].clear()
            if key == "late":
                store["visits"][2]["end"] += 1000
            if key == "source":
                store["sets"]["revised"]["source"][4][3] = "94000"
            with self.subTest(key=key), self.assertRaises(ValueError):
                subject.summarize(raw)

    def test_preserve_source_csv_including_bom(self):
        with tempfile.TemporaryDirectory() as tmp:
            name = "native-seoul.csv"
            path = Path(tmp)
            (path / name).write_bytes((subject.SAMPLES / name).read_bytes()[3:])
            with self.assertRaises(ValueError):
                subject.verify(path)


if __name__ == "__main__":
    unittest.main()

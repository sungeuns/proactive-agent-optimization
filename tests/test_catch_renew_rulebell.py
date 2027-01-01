"""A store that changes order limits while remaining at the same price."""

import copy
import json
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_rulebell as report
from optional import catch_renew_rulebell_kit as kit
from optional import catch_renew_rulebell_selective as selective
from tools import offerwatch_renew_rulebell as check


class MenuAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.observed = kit.observed(report.load("grid"))

    def audit(self, rows):
        return check.audit(rows, ["OW-Q", "OW-S"], 4000)

    def test_decisions(self):
        d = self.audit(self.observed)
        self.assertEqual(d["next"], "review")
        self.assertEqual(
            d["counts"],
            {
                "snapshots": 7,
                "orders": 28,
                "eligible": 16,
                "review": 4,
                "reviewEligible": 2,
                "priceErrors": 0,
                "htmlFalse": 12,
                "htmlMiss": 0,
                "apiFalse": 8,
                "apiMiss": 0,
                "sellerFalse": 0,
                "sellerMiss": 0,
            },
        )
        self.assertEqual(self.audit(self.observed[:-1])["next"], "shadow")

    def test_discrepancies_stop_even_with_unknown_rows(self):
        for position, total, field in [
            (0, 196001, "priceErrors"),
            (1, None, "sellerFalse"),
            (3, 388000, "sellerMiss"),
        ]:
            rows = copy.deepcopy(self.observed)
            rows[0]["cart"][position] = total
            result = self.audit(rows)
            self.assertEqual(result["counts"][field], 1)
            self.assertEqual(result["next"], "stop")

    def test_bad_data(self):
        sample = self.observed[0]
        for change in (
            {"api": [2, False]},
            {"cart": [True, None, None, None]},
            {"cart": [0, None, None, None]},
            {"cart": []},
            {"api": [4]},
            {"seller": "null"},
            {"html": None},
            {"extra": "secret"},
            {"seller": sample["seller"].replace("OW-S", "OW-Z")},
            {"seller": '{"allowed":[],"allowed":null}'},
            {"seller": sample["seller"].replace('"11",', "")},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.audit([sample | change])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.json"
            for raw in (
                b'[{"api":[],"api":[]}]',
                b"[NaN]",
                b"[]",
                b"\xff",
            ):
                path.write_bytes(raw)
                with self.assertRaises(ValueError):
                    check.main([str(path), "OW-Q", "OW-S", "4000"])
            valid = json.dumps(self.observed).encode()
            path.write_bytes(valid)
            with (
                patch.object(check, "MAX_BYTES", len(valid) - 1),
                self.assertRaises(ValueError),
            ):
                check.main([str(path), "OW-Q", "OW-S", "4000"])
            with patch.object(check, "MAX_BYTES", len(valid)):
                self.assertEqual(
                    check.main([str(path), "OW-Q", "OW-S", "4000"])["next"], "review"
                )

    def test_actual_only_when_unknown(self):
        select = selective.pick.local
        for source, valid in ((self.observed[0], False), (self.observed[1], True)):
            row = {"seller": source["seller"], "carts": [None]}
            self.assertEqual(select(row, "selective")[0], "count" if valid else "limit")
            with self.assertRaises(ValueError):
                select({**row, "carts": [{"cart": 388000}]}, "selective")
        unknown = {"seller": self.observed[-1]["seller"], "carts": [None]}
        with self.assertRaises(ValueError):
            select(unknown, "selective")
        for total, kind in ((None, "limit"), (388000, "count")):
            self.assertEqual(
                select({**unknown, "carts": [{"cart": total}]}, "selective")[0], kind
            )

    def test_private_demo_rejects_session_gaps(self):
        demo = runpy.run_path(str(kit.ROOT / "examples/renew-rulebell/pipe_demo.py"))
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            for key, value in kit.engine().items():
                if key in ("history.jsonl", "compare.py", "choices.py"):
                    (p / key).write_bytes(value)
            self.assertEqual([k[-1] for k in demo["signals"](p)], [0, 4, 4])
            log = p / "history.jsonl"
            rows = [json.loads(s) for s in log.read_text().splitlines()]
            for change in (
                {"ms": rows[1]["ms"] + 3000},
                {"seq": 2},
                {"seller": rows[1]["seller"]},
            ):
                bad = copy.deepcopy(rows)
                bad[2].update(change)
                log.write_text("\n".join(map(json.dumps, bad)))
                with self.assertRaises(RuntimeError):
                    demo["signals"](p)


class Measurements(unittest.TestCase):
    def test_cart_switches(self):
        result = report.switches()
        self.assertEqual(
            (result["triples"], result["changes"], result["changesSamePublic"]),
            (229, 101, 101),
        )
        self.assertEqual(result["sameWhole"], 0)
        self.assertEqual(result["sameFormIgnoringQuantityId"], 229)

    def test_reject_changed_signal_or_bad_clock(self):
        for mutation in ("price", "time", "wrongPacket"):
            d = report.load("first")
            row = d["rows"][1]
            if mutation == "price":
                row["store"]["seller"] = row["store"]["seller"].replace(
                    "96000", "95999"
                )
            elif mutation == "time":
                row["store"]["apiStart"] = 0
            else:
                row["packets"][0]["body"][1] = 97000
            with self.assertRaises(ValueError):
                report.timeline(d)

    def test_measured_cart_grid(self):
        first = json.loads(report.OUT.read_bytes())
        for key in ("grid", "mirror"):
            r = first[key]["rules"]["two"]
            self.assertEqual(
                [r["orders"], r["eligible"], r["skipFalse"]], [1532, 869, 111]
            )
            d = first[key]["supported"]
            self.assertEqual(
                [d["orders"], d["menuFalse"], d["menuMiss"], d["menuReview"]],
                [3236, 0, 0, 0],
            )
        self.assertEqual(
            [m["timely"]["500"] for m in first["screens"]["lanes"]], [6, 12, 30, 28]
        )

    def test_measurement_uses_no_cart_for_known_menu(self):
        record = selective.load("first")
        matched, stats = selective.inspect(record)
        self.assertEqual([stats["checks"], stats["withoutCart"]], [3, 97])
        self.assertEqual(sum(x["carts"] == [None] for _, x, _, _ in matched), 97)
        record["rows"][0]["store"]["carts"][0] = {"valid": True}
        with self.assertRaises(ValueError):
            selective.inspect(record)

    def test_complete_saved_screen_series(self):
        for name in ("first", "repeat"):
            d = selective.load(name)
            records, s = selective.inspect(d)
            rows, capture = report.timeline(d, records, selective.pick.CHANNELS)
            self.assertGreater(capture["samples"], 1000)
            self.assertEqual((len(rows), s["apiCandidates"], s["checks"]), (20, 35, 3))
            self.assertEqual(report.counts(rows)["lanes"][2]["false"], 0)


if __name__ == "__main__":
    unittest.main()

import io
import json
import unittest
from copy import deepcopy
from itertools import product
from unittest.mock import patch
from zipfile import ZipFile

from optional import catch_renew_usual as study
from optional import catch_renew_usual_guard as guard
from optional import catch_renew_usual_kit as kit
from optional import catch_renew_usual_proof as proofs
from optional import catch_renew_usual_timing as timing
from tools import offerwatch_renew_usual as model
from tools import offerwatch_renew_usual_dates as dates
from tools import offerwatch_renew_usual_pilot as pilot


class Practice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with ZipFile(io.BytesIO(kit.bundle())) as z:
            if z.testzip():
                raise ValueError("Broken exercise")
            cls.files = {n: z.read(n) for n in z.namelist()}

    def run_bill(self, watch=None, receipts=None, cart=None, at=1800000001000, **kw):
        f = self.files
        return pilot.check(
            f["notice.json"],
            "json",
            watch or f["watch.csv"],
            receipts or f["receipts.csv"],
            cart or f["cart.csv"],
            at,
            **kw,
        )

    def test_demo(self):
        self.assertEqual(
            pilot.demo(),
            {"confirmed": 1, "rebound": 0, "conflict": 0, "alerts": 0, "orders": 0},
        )
        self.assertEqual(self.run_bill()["revision"], 9)
        self.assertEqual(
            self.run_bill(hint=115, limit=4)["consulted"], [-2, -3, -6, -7]
        )
        self.assertFalse(self.run_bill(hint=124, limit=4)["candidate"])
        self.assertFalse(self.run_bill(hint=124, limit=5)["candidate"])
        self.assertTrue(self.run_bill(hint=124, limit=6)["candidate"])

    def test_policy_rebound(self):
        f = self.files
        self.assertEqual(
            pilot.compare(f["return.csv"], 100000, 5000)["previous"], "candidate"
        )
        self.assertEqual(pilot.compare(f["return.csv"], 100000, 5000)["third"], "skip")
        for threshold in (4999, 5000, 5001):
            v = pilot.compare(f["week.csv"], 100000, threshold)
            self.assertEqual(v["third"], v["week"])
            self.assertEqual(v["third"] == "candidate", threshold <= 5000)

    def test_import(self):
        raw = self.files["week.csv"]
        custom = b"\xef\xbb\xbf" + raw.replace(b"\n", b"\r\n")
        self.assertEqual(model.read_days(custom), model.read_days(raw))
        for item in (
            raw + b"\n",
            raw * 2,
            raw.replace(b"-3", b"-2"),
            raw.replace(b"100000", b""),
            raw.replace(b"105000", b"0"),
            raw.replace(b"105000", b"05"),
            raw.replace(b"105000", b"=A5"),
            raw.replace(b"105000", b"1000000000"),
        ):
            with self.assertRaises(ValueError):
                model.read_days(item)

    def test_contract(self):
        f = self.files
        for fmt in ("html", "json"):
            packet = f["notice." + fmt]
            self.assertNotIn(b"budget", packet)
            self.assertNotIn(b"consent", packet)
            for tail in (b" ", b"\x00", b"{}", packet, b"x" * 4096):
                with self.assertRaises(ValueError):
                    model.receive(packet + tail, fmt, "third")
            with self.assertRaises(ValueError):
                model.receive(packet, fmt, "week")
            with self.assertRaises(ValueError):
                pilot.publish(
                    f["week.csv"], f["terms.csv"].replace(b"17999136", b"17999135"), fmt
                )

    def test_permissions(self):
        data = self.files["watch.csv"]
        self.assertEqual(self.run_bill(watch=data[:-2] + b"0\n")["reason"], "revoked")
        self.assertFalse(
            self.run_bill(watch=data.replace(b",1,1", b",9,1"))["candidate"]
        )
        self.assertFalse(
            self.run_bill(watch=data.replace(b"5000", b"5001"))["candidate"]
        )
        for bad in (data * 2, data[:-2] + b"01", data.replace(b"63122", b"04524")):
            with self.assertRaises(ValueError):
                self.run_bill(watch=bad)

    def test_receipt_provenance(self):
        data = self.files["receipts.csv"]
        for changed in (
            data.replace(b"RP-01", b"RP-02"),
            data.replace(b"63122", b"04524"),
            data.replace(b"17999136", b"17999135"),
            data + data.splitlines()[-1],
        ):
            with self.assertRaises(ValueError):
                self.run_bill(receipts=changed)
        self.assertFalse(
            self.run_bill(receipts=b"\n".join(data.splitlines()[:-1]))["candidate"]
        )
        self.assertEqual(
            self.run_bill(receipts=data.replace(b"105000", b"99000", 1))["reason"],
            "history_conflict",
        )

    def test_receipts_partial(self):
        lines = self.files["receipts.csv"].splitlines()

        def select(skip):
            return b"\n".join(x for i, x in enumerate(lines) if i not in skip)

        self.assertTrue(self.run_bill(receipts=select({3, 4}))["candidate"])
        self.assertEqual(
            self.run_bill(receipts=select({1, 3, 4}))["reason"], "unverified_history"
        )

    def test_cart(self):
        data = self.files["cart.csv"]
        for k, v in (
            (b",9,", b",8,"),
            (b",1,", b",0,"),
            (b"4000", b"4001"),
            (b"RP-01", b"RP-02"),
            (b"0500", b"1500"),
        ):
            self.assertFalse(self.run_bill(cart=data.replace(k, v))["candidate"])
        for at in (1799999999999, 1800000024500, 1800000025000):
            self.assertFalse(self.run_bill(at=at)["candidate"])

    def test_no_observation(self):
        for method in ("third", "week"):
            history = [105000] * 6 + [None]
            facts = model.evidence(history, method)
            self.assertEqual(
                model.evaluate(None, 100000, method, facts, 100000, 5000), "hold"
            )
            self.assertEqual(
                model.evaluate(None, 100001, method, facts, 100000, 5000), "skip"
            )
        self.assertEqual(model.bounds([None] * 7), [1, model.MAX])
        self.assertEqual(model.bounds([None, None] + [105000] * 5), [105000, 105000])

    def test_hourly_daily_independent(self):
        for high in (12, 13, 24):
            for missing in (0, 1, 12):
                for days in (4, 5, 7):
                    week = [
                        [
                            (None if h < missing else 105000 if h < high else 99000)
                            for h in range(24)
                        ]
                        if i < days
                        else [99000] * 24
                        for i in range(7)
                    ]
                    data = "day,hour,total_krw\n" + "".join(
                        f"{i - 7},{j},{v or ''}\n"
                        for i, row in enumerate(week)
                        for j, v in enumerate(row)
                    )
                    lo, hi = timing.reference_bounds(week)
                    self.assertEqual(
                        pilot.hourly(data.encode()), [lo or 1, hi or model.MAX]
                    )
        with self.assertRaises(ValueError):
            pilot.hourly(self.files["hours.csv"].replace(b"-7,1,", b"-7,0,"))

    def test_impossible_claim(self):
        self.assertEqual(
            model.evaluate(
                109000, 100000, "checked", [109000], 100000, 5000, sample=[100000] * 3
            ),
            "conflict",
        )
        for num in (0, True, 1.0, 200, -1, 127):
            with self.assertRaises(ValueError):
                dates.order(num)
        for bad in ([1, 2, 3, 4, None, None, None], [1, 2, 3, 4, 0, None, None]):
            with self.assertRaises(ValueError):
                dates.suggest(bad)

    def test_hint_exact_cost(self):
        for prices in product((100001, 105000, 108000), repeat=7):
            if sum(x >= 105000 for x in prices) < 5:
                continue
            result = dates.verify(
                dates.suggest(list(prices)), prices[-1], 105000, prices.__getitem__, 5
            )
            self.assertTrue(result["verified"])
            self.assertEqual(len(result["read"]), 5 - int(prices[-1] >= 105000))
            self.assertNotIn(6, result["read"])


class Evidence(unittest.TestCase):
    def test_histograms(self):
        data = json.loads(proofs.OUT.read_bytes())
        self.assertEqual(proofs.payload(data["histogram"]), data)
        self.assertEqual(data["test"], {"trials": 8064, "unsupported": 0})
        self.assertEqual(sum(d["5"]["hint"] for d in data["budgets"].values()), 5550)
        hist = deepcopy(data["histogram"])
        hist["1"]["0"] = 1
        with self.assertRaises(ValueError):
            proofs.payload(hist)

    def test_study(self):
        data = study.payload()
        self.assertEqual(data, json.loads(study.OUT.read_bytes()))
        self.assertEqual(data["total"]["cases"], 360)
        self.assertEqual(data["total"]["screens"]["wrong"], 60)
        for fmt in ("html", "json"):
            self.assertEqual(data["groups"]["ordinary"]["third"][fmt]["recheck"], 10)
            self.assertEqual(
                data["groups"]["ordinary"]["previous"][fmt]["screens"]["wrong"], 8
            )
            self.assertEqual(
                data["groups"]["misstated"]["checked"][fmt]["screens"]["wrong"], 2
            )
            for name in model.METHODS:
                self.assertEqual(
                    data["groups"]["control"][name][fmt]["screens"], {"quiet": 4}
                )

    def test_receipt(self):
        shop = study.read("first")
        shop["runs"][0]["days"][0]["check"][2]["bill"]["shipping"] += 1
        with self.assertRaises(ValueError):
            study.audit(shop, False)

    def test_digest(self):
        with patch.dict(study.PINS, first="0" * 64), self.assertRaises(ValueError):
            study.read("first")

    def test_claim(self):
        shop = study.read("first")
        shop["runs"][1]["lanes"][0]["sha"] = "0" * 64
        with self.assertRaises(ValueError):
            study.audit(shop, False)

    def test_saved_screen(self):
        shop = study.read("first")
        shop["runs"][0]["frames"][0][0][1] = "INVALID"
        with self.assertRaises(ValueError):
            study.audit(shop, False)

    def test_followup(self):
        data = guard.payload()
        self.assertEqual(data, json.loads(guard.OUT.read_bytes()))
        self.assertEqual(data["total"]["cases"], 160)
        bad = data["groups"]["misstated"]
        self.assertEqual(bad["third"]["sent"], 8)
        for m in ("recent4", "hint4", "recent5", "hint5"):
            self.assertEqual(bad[m]["recheck"], 0)
            self.assertEqual(data["groups"]["control"][m]["sent"], 0)

    def test_dates(self):
        shop = guard.read("first")
        lane = next(r for case in shop["runs"] for r in case["lanes"] if r["read"])
        lane["read"][0] = 6
        with self.assertRaises(ValueError):
            guard.audit(shop, False)

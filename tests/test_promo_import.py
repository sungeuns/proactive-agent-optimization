import copy
import io
import json
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import promo_evidence as evidence
from optional import promo_page
from tools import perks, promo_import, promo_kit, promo_replay, resend

AT = "2026-12-26T05:08:48Z"


def sample(name):
    return perks.read(evidence.SAMPLES / (name + ".json"))


class ImportTest(unittest.TestCase):
    def setUp(self):
        self.permit = sample("permit")
        self.snapshot = sample("after")
        self.row = self.snapshot["rows"][2]
        self.p = self.row["promotion"]
        self.a = self.p["attributes"]
        self.window = self.permit["window"]

    def convert(self, at=AT):
        return promo_import.convert(self.permit, self.snapshot, at)

    def test_one_bit(self):
        original = sample("before")
        self.assertEqual(self.convert(), sample("seller"))
        old = promo_import.convert(self.permit, original, AT)
        self.assertEqual(old["coupons"][2]["free"], False)
        original["rows"][2]["free"] = True
        self.assertEqual(self.snapshot, original)
        self.snapshot["rows"].reverse()
        self.assertEqual(self.convert(), sample("seller"))
        local = sample("local")
        doc = self.convert()
        msg = resend.revise((local["campaign"], 1, old), doc, True)
        second = resend.parse(msg)
        self.assertEqual(second[1], 2)
        self.assertEqual(resend.revise(second, doc, True), msg)
        self.assertEqual(
            resend.plan(local, doc["until"], [second])["status"], "expired"
        )

    def test_public_output(self):
        self.a["longTitle"] = "<script>private@example.invalid</script>"
        self.a["promotionDestinations"] = ["FREE_LISTINGS"]
        output = self.convert()
        self.assertEqual(output, sample("seller"))
        for word in [
            "gla_",
            "private",
            "approved_codes",
            "ceiling",
            "window",
            "language",
        ]:
            self.assertNotIn(word, perks.render(output, True))

    def test_no_partial_approvals(self):
        for obj, key, value in [
            (self.permit, "public_approved", 1),
            (self.permit, "language", "ko"),
            (self.permit, "item", "gla_5"),
            (self.permit["approved"], "gla_22", "private"),
            (self.permit, "approved", None),
            (self.snapshot, "rule", "min_amount"),
            (self.snapshot, "sku", "OTHER"),
            (self.snapshot, "shipping", True),
            (self.snapshot, "rows", self.snapshot["rows"][:-1]),
            (self.snapshot, "rows", self.snapshot["rows"][:-1] + [self.row]),
            (self.row, "unrestricted", False),
            (self.row, "free", 1),
            (self.row, "native_percent", 12),
            (self.p, "targetCountry", "US"),
            (self.p, "redemptionChannel", ["IN_STORE"]),
            (self.p, "promotionId", []),
            (self.a, "offerType", "NO_CODE"),
            (self.a, "genericRedemptionCode", "other"),
            (self.a, "itemIdInclusion", ["gla_11"]),
            (self.a, "itemIdExclusion", ["gla_10"]),
            (self.a, "productApplicability", "ALL_PRODUCTS"),
            (self.a, "audience", "MEMBERS"),
            (self.a, "couponValueType", "FREE_SHIPPING_STANDARD"),
            (self.a, "percentOff", "13"),
            (self.a, "minimumPurchaseQuantity", "2"),
            (self.a, "limitValue", {}),
            (self.a["moneyOffAmount"], "currencyCode", "USD"),
            (self.a["moneyOffAmount"], "amountMicros", "11500000001"),
            (self.a["moneyOffAmount"], "amountMicros", 11500000000),
            (self.a["moneyOffAmount"], "amountMicros", "0"),
        ]:
            before = obj.copy()
            obj[key] = value
            with self.subTest(field=key), self.assertRaises(ValueError):
                self.convert()
            obj.clear()
            obj.update(before)
        for obj, key in [
            (self.row, "free"),
            (self.row, "unrestricted"),
            (self.p, "contentLanguage"),
            (self.a, "moneyOffAmount"),
            (self.window, "endTime"),
        ]:
            before = obj.pop(key)
            with self.assertRaises(ValueError):
                self.convert()
            obj[key] = before

    def test_time_intersection(self):
        self.a["promotionDisplayTimePeriod"] = {
            "startTime": "2026-12-26T14:08:48+0900",
            "endTime": "2026-12-26T10:38:51+05:30",
        }
        self.assertEqual(self.convert()["until"], "2026-12-26T05:08:51Z")
        for at in ("2026-12-26T05:08:47Z", "2026-12-26T05:08:51Z"):
            with self.assertRaises(ValueError):
                self.convert(at)
        self.window["endTime"] = "2026-12-26T05:08:49Z"
        self.assertEqual(self.convert()["until"], self.window["endTime"])
        for k in [
            "2026-12-26",
            "2026-12-26T05:08:48-0000",
            "2026-12-26T05:08:49Z",
            "2026-12-26T05:08:48.4Z",
        ]:
            self.window["startTime"] = k
            with self.assertRaises(ValueError):
                self.convert()

    def test_percent_collision_and_minimum(self):
        del self.a["moneyOffAmount"]
        self.a.update(
            percentOff="23",
            couponValueType="PERCENT_OFF",
            minimumPurchaseAmount={
                "amountMicros": "110001000000",
                "currencyCode": "KRW",
            },
        )
        for pct in ("23", None, 22, 22.5, 23.0, True):
            self.row["native_percent"] = pct
            with self.assertRaises(ValueError):
                self.convert()
        self.row["native_percent"] = 23
        doc = self.convert()
        self.assertEqual(doc["coupons"][2]["amount"], 23)
        self.assertEqual(
            perks.rank(doc, sample("local")["approval"], AT)["candidates"], []
        )

    def test_runnable_zip(self):
        content = promo_kit.package()
        self.assertEqual(content, promo_kit.package())
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "example.zip"
            path.write_bytes(content)
            with zipfile.ZipFile(io.BytesIO(content)) as z:
                self.assertEqual(len(z.namelist()), 18)
                self.assertIsNone(z.testzip())
                z.extractall(root)

            def run(*args, ok=True):
                r = subprocess.run(
                    [sys.executable, "-I", "-B", *args],
                    cwd=root,
                    check=False,
                    timeout=10,
                    capture_output=True,
                )
                self.assertEqual(r.returncode, 0 if ok else 2, r.stderr)
                if ok:
                    return json.loads(r.stdout)
                self.assertFalse(r.stdout)
                self.assertNotIn(b"confidential", r.stderr)

            demo = promo_replay.replay(lambda name: (root / name).read_bytes())
            self.assertEqual(run(path), demo)
            self.assertEqual(run("."), demo)
            self.assertEqual(demo["after"]["candidates"][0]["estimate"], 98500)
            prefix = "examples/promotions/"
            self.assertEqual(
                run(path, prefix + "permit.json", prefix + "after.json", "--at", AT),
                sample("seller"),
            )
            (root / "bad.json").write_text('{"a":"confidential","a":2}')
            run(path, prefix + "permit.json", "bad.json", "--at", AT, ok=False)


class TestReconstruction(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.initial = evidence.load()
        cls.paired = evidence.load(True)

    def test_delivery(self):
        for paired, (_, rows) in enumerate((self.initial, self.paired)):
            self.assertEqual(sum(r["eligible"] for r in rows), 12)
            by = evidence.summary(rows[:12])
            for key, expected in {
                "face": 12,
                "two": 23,
                "largest": 78,
                "all": 144,
                "html": 12,
                "typed": 12,
            }.items():
                self.assertEqual(by[key]["checks"], expected)
            self.assertEqual(by["face"]["saved"], 1)
            self.assertEqual(by["face"]["messages"], 24 if paired else 12)
            for key in ("html", "typed", "manual", "largest", "all"):
                self.assertEqual(by[key]["saved"], 12)
                self.assertEqual(by[key]["confirmed"] + by[key]["unknown"], 12)
            self.assertEqual(
                (by["html"]["confirmed"], by["typed"]["confirmed"]),
                (12, 11) if paired else (11, 12),
            )
            for d in evidence.summary(rows).values():
                self.assertFalse(d["bad"])
            for d in evidence.summary(rows[12:]).values():
                self.assertFalse(d["saved"])

    def test_snapshot_tamper(self):
        for key in ("approved", "language", "free", "mail", "receipt"):
            r = copy.deepcopy(self.paired[0][0])
            if key == "approved":
                ok = r["permit"]["approved"]
                ok["gla_999"] = ok.pop("gla_31")
                for frame in r["frames"]:
                    frame["snapshot"]["rows"][-1]["promotion"]["promotionId"] = (
                        "gla_999"
                    )
            if key == "language":
                r["permit"]["language"] = "ko"
                for frame in r["frames"]:
                    for entry in frame["snapshot"]["rows"]:
                        entry["promotion"]["contentLanguage"] = "ko"
            if key == "free":
                r["frames"][1]["snapshot"]["rows"][0]["free"] = False
            if key == "mail":
                r["read"]["face"]["mail"][1] = r["read"]["html"]["mail"][1]
            if key == "receipt":
                r["receipts"]["typed"]["total"] += 1
            with self.subTest(key=key), self.assertRaises(ValueError):
                evidence.verify(r, 0, True)

    def test_embedded_data(self):
        for k, v in evidence.samples(*self.initial, self.paired).items():
            self.assertEqual(sample(k), v)
        self.assertEqual(promo_page.PAGE.read_text(), promo_page.page())

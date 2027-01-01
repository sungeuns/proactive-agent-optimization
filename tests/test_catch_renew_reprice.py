import io
import json
import unittest
from copy import deepcopy
from unittest.mock import patch
from zipfile import ZipFile

from optional import catch_renew_reprice as study
from optional import catch_renew_reprice_duration as follow
from optional import catch_renew_reprice_kit as kit
from tools import offerwatch_renew_reprice as link
from tools import offerwatch_renew_reprice_pilot as pilot
from tools.offerwatch_renew_reprice_duration import duration


class PublicEvidence(unittest.TestCase):
    def setUp(self):
        self.data = kit.source("examples/renew-reprice/observations.csv")
        self.rows = pilot.read_csv(self.data)
        self.now = self.rows[-1][4]

    def test_same_fields(self):
        for fmt in ("html", "json"):
            packet = pilot.convert("publish", self.data, fmt)
            self.assertEqual(pilot.convert("convert", packet, fmt), self.data)
            self.assertEqual(
                pilot.convert("publish", self.data.replace(b"\n", b"\r\n"), fmt), packet
            )
            self.assertNotIn(b"budget", packet)
            self.assertNotIn(b"consent", packet)

    def test_rogue_rows(self):
        for fmt in ("html", "json"):
            packet = link.pack(self.rows, fmt)
            for extra in (b"\x00", b"<p>0</p>", b" ", packet, b"x" * 4096):
                with self.assertRaises(ValueError):
                    link.unpack(packet + extra, fmt)
        for raw in (
            self.data + b"\n",
            self.data * 2,
            self.data.replace(b"RP-01", b"=A10"),
            self.data.replace(b"4001", b"+4001"),
            self.data.replace(b"63122", b"0001"),
            self.data.replace(b"4001", b"04001"),
        ):
            with self.assertRaises(ValueError):
                pilot.read_csv(raw)

    def test_no_invented_history(self):
        for i, val in enumerate(
            ("Other", "RP-02", "04524", 4, self.rows[0][4], 0, -1, True, self.now)
        ):
            rows = deepcopy(self.rows)
            rows[1][i] = val
            with self.assertRaises(ValueError):
                link.validate(rows)
        with self.assertRaises(ValueError):
            link.validate(self.rows[::-1])

    def test_exact_threshold(self):
        for cap, expected in ((99999, False), (100000, True), (100001, False)):
            self.assertIs(
                link.proof(*self.rows, cap, 1, self.now, consent=True), expected
            )
        for i in (0, 1):
            rows = deepcopy(self.rows)
            rows[i][7] = 0
            self.assertFalse(link.proof(*rows, 100000, 1, self.now, consent=True))

    def test_consent_and_seen(self):
        for flag in (False, None, 1, "yes"):
            self.assertFalse(link.proof(*self.rows, 100000, 1, self.now, consent=flag))
        for rev in (2, 3, 4):
            self.assertFalse(
                link.proof(*self.rows, 100000, rev, self.now, consent=True)
            )
        with self.assertRaises(ValueError):
            link.proof(*self.rows, 100000, True, self.now, consent=True)

    def test_age_and_expiry(self):
        for now in (self.now - 1, self.rows[-1][-1]):
            self.assertFalse(link.proof(*self.rows, 100000, 1, now, consent=True))
        self.rows[1][8] = self.now + 90000
        for delay in (30000, 30001):
            self.assertIs(
                link.proof(*self.rows, 100000, 1, self.now + delay, consent=True),
                delay == 30000,
            )

    def test_demo(self):
        self.assertEqual(
            pilot.demo(),
            {
                "currentOnly": 0,
                "withHistory": 1,
                "afterRestart": 1,
                "alreadyHandled": 0,
                "afterRevoke": 0,
            },
        )

    def test_unrequested_wake(self):
        host = link.Session(None)
        with self.assertRaises(ValueError):
            host.event(
                {
                    "jsonrpc": "2.0",
                    "method": "notifications/resources/updated",
                    "params": {"uri": link.URI + "-other"},
                }
            )
        self.assertEqual(host.notices, 0)

    def test_local_filter(self):
        watch = kit.source("examples/renew-reprice/watch.csv")
        cart = kit.source("examples/renew-reprice/cart.csv")
        at = self.now + 1000
        allow = watch.replace(b",1000,", b",1,")
        for fmt in ("html", "json"):
            packet = link.pack(self.rows, fmt)
            self.assertEqual(
                pilot.check(packet, fmt, watch, cart, at)["reason"], "small_change"
            )
            self.assertEqual(
                pilot.check(packet, fmt, allow, cart, at),
                {"candidate": True, "revision": 3, "timeoutMs": 3680},
            )
            self.assertEqual(
                pilot.check(packet, fmt, allow[:-2] + b"0\n", cart, at)["reason"],
                "revoked",
            )
            self.assertEqual(
                pilot.check(packet, fmt, allow, cart, self.rows[-1][-1] - 1000)[
                    "reason"
                ],
                "not_enough_time",
            )
            self.assertEqual(
                pilot.check(link.pack(self.rows[1:], fmt), fmt, allow, cart, at)[
                    "reason"
                ],
                "no_history",
            )

    def test_separate_cart(self):
        watch = kit.source("examples/renew-reprice/watch.csv").replace(
            b",1000,", b",1,"
        )
        cart = kit.source("examples/renew-reprice/cart.csv")
        packet = link.pack(self.rows, "json")
        for old, new in (
            (b"RP-01", b"RP-02"),
            (b",3,", b",4,"),
            (b"63122", b"04524"),
            (b"4000", b"4001"),
            (b"1500", b"2100"),
            (b"1500", b"0900"),
            (b",1,", b",0,"),
        ):
            self.assertEqual(
                pilot.check(
                    packet, "json", watch, cart.replace(old, new), self.now + 1000
                )["reason"],
                "cart_mismatch",
            )
        for bad in (
            watch * 2,
            watch.replace(b"63122", b"04524"),
            watch[:-2] + b"2",
            watch[:-2] + b"01",
        ):
            with self.assertRaises(ValueError):
                pilot.check(packet, "json", bad, cart, self.now + 1000)

    def test_kit(self):
        with ZipFile(io.BytesIO(kit.bundle())) as b:
            self.assertIsNone(b.testzip())
            self.assertEqual(
                b.read("OfferWatch-CartChecks.pyz"), pilot.local_app().read_bytes()
            )
            for fmt in ("html", "json"):
                self.assertEqual(link.unpack(b.read("notice." + fmt), fmt), self.rows)

    def test_duration(self):
        self.assertEqual(duration(4000, 0), 3680)
        self.assertEqual(duration(4000, 2550), 1130)
        self.assertEqual(duration(4000, 2580), 1100)
        for now in (2581, 4000, 4200):
            self.assertIsNone(duration(4000, now))
        self.assertEqual(duration(50000, 1), 3680)
        for invalid in (None, -1, 1.0, True):
            with self.assertRaises(ValueError):
                duration(4000, invalid)


class RealDisplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shop = study.read("first")

    def test_replay(self):
        result = study.payload()
        self.assertEqual(result, json.loads(study.OUT.read_bytes()))
        self.assertEqual(result["total"]["sent"], 172)
        self.assertEqual(result["total"]["screens"]["shown"], 153)
        self.assertEqual(result["total"]["screens"]["unknown"], 1)
        for fmt in ("html", "json"):
            self.assertEqual(result["ordinary"]["before"][fmt]["screens"]["shown"], 21)
            self.assertEqual(result["ordinary"]["before"][fmt]["woke"], 24)
            self.assertEqual(result["ordinary"]["all"][fmt]["burden"], 288)

    def test_pinned(self):
        with patch.dict(study.PINS, first="0" * 64), self.assertRaises(ValueError):
            study.read("first")

    def test_receipt(self):
        shop = deepcopy(self.shop)
        shop["runs"][0]["pre"][2]["bill"]["shipping"] -= 1
        with self.assertRaises(ValueError):
            study.audit(shop, False)

    def test_packet(self):
        shop = deepcopy(self.shop)
        shop["runs"][0]["lanes"][4]["sha"] = "0" * 64
        with self.assertRaises(ValueError):
            study.audit(shop, False)

    def test_mcp(self):
        shop = deepcopy(self.shop)
        shop["runs"][0]["lanes"][4]["again"] = []
        with self.assertRaises(ValueError):
            study.audit(shop, False)

    def test_unknown_frame(self):
        case = deepcopy(self.shop["runs"][0])
        screen = case["lanes"][4]
        case["frames"][2][4][1] = "unknown"
        self.assertEqual(
            study.visible(
                screen, case["frames"], case["start"] * study.MS, case["sku"], True
            ),
            ("unknown", None),
        )

    def test_adaptive(self):
        result = follow.payload()
        self.assertEqual(result, json.loads(follow.OUT.read_bytes()))
        for key in ("flat", "late", "withdraw"):
            for group in result["controls"][key].values():
                self.assertEqual(group["screens"], {"quiet": 4})
        for fmt in ("html", "json"):
            self.assertEqual(result["ordinary"]["current"][fmt]["sent"], 0)
            self.assertEqual(result["ordinary"]["before"][fmt]["burden"], 24)
            self.assertEqual(result["ordinary"]["one"][fmt]["burden"], 24)

    def test_expired_timer(self):
        case = follow.read("first")["runs"][0]
        timer = next(t for t in case["timers"] if t)
        timer[1] += 1
        with self.assertRaises(ValueError):
            follow.timers(case)

    def test_comparison(self):
        item = {
            "store": "first",
            "scene": "normal",
            "sku": "A",
            "format": "html",
            "method": "one",
            "burden": 1,
            "eligible": True,
            "bytes": 5,
            "screen": "miss",
        }
        for k, v in (
            ("store", "repeat"),
            ("method", "all"),
            ("bytes", 8),
            ("format", "json"),
        ):
            with self.assertRaises(ValueError):
                follow.compare({"runs": [item]}, {"runs": [item | {k: v}]})

"""Offline replay and fault tests for the four paths sharing per-path display slots."""

import json
import unittest
from collections import Counter

from optional import catch_renew_dispatch as study


class DispatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = study.verified()
        cls.raw = [json.dumps(doc) for doc in cls.docs]

    def reject(self, mutate, run=0):
        # Start after the outer digest check so the evidence audit itself is exercised.
        doc = json.loads(self.raw[run])
        mutate(doc["data"])
        with self.assertRaises(ValueError):
            study.audit(doc)

    def test_first_order(self):
        rows = study.audit(self.docs[0])
        s = study.summary(rows)
        self.assertEqual(s["decisions"], 144)
        self.assertEqual(
            s["statuses"],
            {"sent": 108, "late": 10, "reject": 12, "empty": 2, "off": 12},
        )
        main = [r for r in rows if r["case"].isdigit()]
        self.assertEqual(
            Counter(r["lane"] for r in main if r["screen"]),
            {0: 12, 1: 18, 2: 12, 3: 18},
        )
        self.assertEqual(
            Counter(r["lane"] for r in main if r["sku"]), {i: 18 for i in range(4)}
        )
        for r in main:
            self.assertEqual((r["format"], r["exact"]), study.lab.LANES[r["lane"]])
            peer = next(
                x for x in main if x["rev"] == r["rev"] and x["lane"] == r["lane"] ^ 2
            )
            self.assertEqual((r["sku"], r["status"]), (peer["sku"], peer["status"]))
        for case, n in (
            ("tie", 3),
            ("join", 3),
            ("miss", 2),
            ("fee", 2),
            ("reserved", 2),
            ("withdraw", 0),
        ):
            self.assertEqual(s["cases"][case], [n] * 4)
        self.assertEqual(s["cases"]["735"], [1, 3, 1, 3])
        for i in range(4):
            selected = [r["sku"] for r in rows if r["case"] == "735" and r["lane"] == i]
            self.assertEqual(
                selected,
                ["OW-B", "OW-C", "OW-A"] if i % 2 else ["OW-A", "OW-B", "OW-C"],
            )

    def test_ranking_is_immutable_and_only_deadline_changes(self):
        for doc in self.docs:
            e = next(e for e in doc["data"]["events"] if e["case"] == "735")
            slot = e["slots"][0]
            catalog = e["slate"]["catalog"]
            keys = slot["keys"]
            before = study.compact([catalog, keys])
            fragments = []
            for lane in study.lab.LANES:
                page = study.lab.page(lane, "735", slot["rev"], catalog, keys)
                self.assertEqual(
                    page["meta"],
                    {
                        "rev": slot["rev"],
                        "series": "735",
                        "shipping": 4000,
                        "keys": keys,
                    },
                )
                self.assertEqual(study.compact([catalog, keys]), before)
                fragments.append(page["raw"])
            markup, timed, trimmed, native = fragments
            self.assertEqual(
                markup, "<!--next-->".join(catalog[key]["html"] for key in keys)
            )
            expected = [catalog[key]["offer"] for key in keys]
            self.assertEqual(native, study.compact(expected))
            copies = json.loads(native)
            for item in copies:
                offer = item["offers"][0]
                due = offer.pop("validThrough")
                suffix = f'<time datetime="{due}">{due}</time>'
                self.assertIn(catalog[item["sku"]]["html"] + suffix, timed)
                timed = timed.replace(suffix, "")
                self.assertIn("priceValidUntil", offer)
                self.assertIn("validThrough", offer["priceSpecification"][0])
            self.assertEqual(trimmed, study.compact(copies))
            self.assertEqual(timed, markup)
            self.assertEqual(study.compact([catalog, keys]), before)

    def test_seller_order_and_slow_controls(self):
        rows = study.audit(self.docs[1])
        self.assertEqual(len(rows), 108)
        main = [r for r in rows if r["case"].isdigit()]
        self.assertEqual(len(main), 72)
        self.assertTrue(all(r["screen"]["match"] for r in main))
        for i in range(4):
            chosen = [r for r in rows if r["lane"] == i and r["case"] == "735"]
            self.assertEqual([r["sku"] for r in chosen], ["OW-B", "OW-C", "OW-A"])
        slow = [r for r in rows if r["case"].startswith("slow")]
        self.assertEqual(len(slow), 36)
        self.assertTrue(all(r["wait"] >= 699 for r in slow))
        self.assertFalse(
            any(r["screen"] for r in slow if r["case"] == "slow357" or r["exact"])
        )
        shown = [r for r in slow if r["screen"]]
        self.assertEqual(len(shown), 4)
        for r in shown:
            self.assertEqual((r["step"], r["sku"]), (0, "OW-A"))
            self.assertGreater(r["screen"]["last"], 3000)
            self.assertLess(r["screen"]["last"], 7000)
            self.assertEqual(r["screen"]["stale"], 0)
        self.reject(lambda d: d["events"][0]["slots"][0]["keys"].reverse(), run=1)

        def remove_delay(d):
            q = d["events"][-1]["slots"][0]["results"][0]["quote"]
            q["end"] = q["bill"]["finished"] + 698

        self.reject(remove_delay, run=1)

    def test_visibility_after_grace_but_before_offer_expiry_is_rejected(self):
        def held_open(d):
            e = next(e for e in d["events"] if e["case"] == "slow735")
            host = e["slots"][0]["results"][0]["host"]
            sku = host["ticket"]["sku"]
            grace = host["submit"] + host["ttl"] + 150 - e["slate"]["base"] * 1000
            frame = next(pair for pair in e["frames"][0] if pair[0] > grace)
            self.assertLess(frame[0], 7000)
            self.assertEqual(frame[1], "blank")
            frame[1] = sku

        self.reject(held_open, run=1)

    def test_joined_item_cannot_appear_in_the_first_request(self):
        for name in ("join", "miss"):
            with self.subTest(name=name):

                def earlier(d, name=name):
                    e = next(e for e in d["events"] if e["case"] == name)
                    e["slots"][0]["keys"].append("OW-B")

                self.reject(earlier)

    def test_source_identity_and_mode(self):
        for name in ("sources", "mode"):
            with self.subTest(name=name):
                doc = json.loads(self.raw[0])
                if name == "sources":
                    doc["sources"]["tools/offerwatch_renew_dispatch.js"] = "edited"
                else:
                    doc["mode"] = "smoke"
                with self.assertRaises(ValueError):
                    study.audit(doc)

    def test_strict_receipt_fields_and_no_ghost_submission(self):
        for name, value in (
            ("rev", True),
            ("bytes", 1997.0),
            ("notification", True),
            ("notification", 0),
            ("ttl", 1170.0),
            ("ttl", 1169),
            ("quote", "changed"),
        ):
            with self.subTest(name=name, value=value):

                def alter(d, name=name, value=value):
                    d["events"][0]["slots"][0]["results"][0]["host"][name] = value

                self.reject(alter)
        for case, slot, lane in [
            ("withdraw", 1, 0),
            ("miss", 2, 1),
            ("reserved", 0, 1),
            ("fee", 0, 0),
        ]:
            for field in ("notification", "submit", "ttl"):
                with self.subTest(case=case, field=field):

                    def ghost(d, case=case, slot=slot, lane=lane, field=field):
                        row = next(e for e in d["events"] if e["case"] == case)
                        row["slots"][slot]["results"][lane]["host"][field] = 1

                    self.reject(ghost)

    def test_reserved_stock_does_not_substitute_for_revocation(self):
        def extra(d):
            result = d["events"][-2]["slots"][0]["results"][1]
            result["revoked"] = result["ask"]["asked"]

        self.reject(extra)

    def test_sustained_visible_and_exclusive_deadline(self):
        frames = [[n, "OW-A"] for n in range(0, 1001, 100)]
        self.assertTrue(study.pixels(frames, "OW-A", 1001)["match"])
        stale = study.pixels(frames, "OW-A", 1000)
        self.assertFalse(stale["match"])
        self.assertEqual(stale["stale"], 1)
        frames[6][0] += 1
        self.assertEqual(study.pixels(frames, "OW-A", 1200)["span"], 500)
        frames[6] = [600, "blank"]
        self.assertEqual(study.pixels(frames, "OW-A", 1200)["span"], 500)

    def test_frame_outage_and_tamper(self):
        def corrupt(d, kind):
            frames = d["events"][0]["frames"][0]
            if kind == "gap":
                for frame in frames[40:]:
                    frame[0] += 90
            elif kind == "missing":
                frames.pop()
            elif kind == "disrupted":
                active = [f for f in frames if f[1] == "OW-A"]
                active[len(active) // 2][1] = "blank"
            elif kind == "timestamp":
                frames[0][0] = False
            elif kind == "before_submit":
                frames[51][1] = "OW-A"
            elif kind == "after_due":
                frames[-1][1] = "OW-C"
            else:
                frames[35][1] = kind

        for kind in (
            "gap",
            "missing",
            "disrupted",
            "timestamp",
            "before_submit",
            "after_due",
            "unknown",
            "OW-A+",
        ):
            with self.subTest(kind=kind):
                self.reject(lambda d, kind=kind: corrupt(d, kind))
        self.reject(lambda d: d["images"].update({"OW-B+": d["images"]["OW-B"]}))

    def test_process_transcript_and_timestamps(self):
        def duplicate(d):
            d["logs"][1]["activity"][0][2] = d["logs"][0]["activity"][0][2]

        def replay(d):
            log = d["logs"][0]["activity"]
            log.append(log[-1])

        def missing_read(d):
            d["logs"][0]["activity"].pop(3)

        def late_signal(d):
            e = d["events"][0]
            e["slots"][0]["sent"] = e["slate"]["base"] * 1000 + 1100

        def time_travel(d):
            r = d["events"][0]["slots"][0]["results"][0]
            r["quote"]["begin"] = r["ask"]["asked"] - 1

        for change in (duplicate, replay, missing_read, late_signal, time_travel):
            with self.subTest(change=change.__name__):
                self.reject(change)

    def test_catalog_and_receipt(self):
        def wrong_body(d):
            d["events"][0]["slate"]["catalog"]["OW-A"]["offer"]["name"] = "Another"

        def wrong_deadline(d):
            e = d["events"][1]
            item = e["slate"]["catalog"]["OW-A"]
            item["until"] += 1

        def wrong_cart(d):
            d["events"][0]["slots"][0]["results"][1]["quote"]["bill"]["zone"] = "04524"

        def wrong_ticket(d):
            d["events"][0]["slots"][0]["results"][1]["host"]["ticket"]["due"] = None

        def duplicate_order(d):
            d["events"][0]["slots"][0]["keys"][1] = "OW-A"

        def no_fee(d):
            d["events"][9]["slots"][0]["results"][0]["quote"]["bill"]["fee"] = 0

        for change in (
            wrong_body,
            wrong_deadline,
            wrong_cart,
            wrong_ticket,
            duplicate_order,
            no_fee,
        ):
            with self.subTest(change=change.__name__):
                self.reject(change)

    def test_withdrawal_and_unexpected_activity(self):
        def early(d):
            r = d["events"][-1]["slots"][0]["results"][0]
            r["revoked"] = r["ask"]["asked"] - 1

        def extra(d):
            d["events"][-1]["slots"][1]["results"][1]["ask"] = {}

        def screen(d):
            d["events"][-1]["frames"][0][85][1] = "OW-A"

        for change in (early, extra, screen):
            with self.subTest(change=change.__name__):
                self.reject(change)

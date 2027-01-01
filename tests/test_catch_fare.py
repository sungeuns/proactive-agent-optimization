"""Replay saved WooCommerce receipts and screen classifications. No live runners."""

import base64
import copy
import io
import json
import unittest
import zlib

from optional import catch_fare as live
from optional import catch_fare_shop as shop
from tools import offerwatch_catch_fare as fare
from tools import offerwatch_catch_fare_cli as cli


def review_input(doc, variant="full"):
    old, new = doc["groups"]
    entries = {}
    for name in doc["ids"]:
        updated = variant == "full" or (variant == "partial" and name in doc["changed"])
        entries[name] = copy.deepcopy((new if updated else old)["entries"][name])
    end = doc["last"]
    return {
        "approved": doc["ids"],
        "products": json.loads(end["raw"]),
        "entries": entries,
        "requested_ms": end["start"],
        "observed_ms": end["end"],
        "now_ms": doc["now"],
        "consent": True,
        "fresh": True,
        "kr_single": True,
    }


def command(name, data):
    return cli.execute([name], io.BytesIO(json.dumps(data).encode()))


class ScreenEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = live.pair()

    def test_both_directions_and_screen_deadlines(self):
        self.assertEqual(
            [run["levels"] for run in self.runs], [[96000, 93000], [93000, 96000]]
        )
        for doc, price_error in zip(self.runs, (4000, -4000), strict=True):
            report = doc["report"]
            self.assertLessEqual(report["gap_ms"], live.screen.MAX_GAP)
            self.assertLessEqual(report["decision_ms"], report["first_ms"][0])
            self.assertLess(report["first_ms"][1], 1000)
            self.assertGreaterEqual(report["duration_ms"][0], 3000)
            self.assertEqual(
                report["score"]["price"], {"exact": 3, "wrong": 3, "held": 0}
            )
            self.assertEqual(
                report["score"]["hold"], {"exact": 3, "wrong": 0, "held": 3}
            )
            self.assertEqual(doc["before"]["orders"], 0)
            actual = {r["sku"]: r["total"] for r in doc["control"]}
            for mode in ("partial", "full"):
                self.assertEqual(
                    report["score"][mode], {"exact": 6, "wrong": 0, "held": 0}
                )
                self.assertEqual(
                    {k: v["total"] for k, v in doc["answers"][mode].items()}, actual
                )
            for sku, value in doc["answers"]["price"].items():
                self.assertEqual(
                    value["total"] - actual[sku],
                    price_error if sku in doc["changed"] else 0,
                )

    def test_fresh_quote_and_partial_recheck_through_cli(self):
        for doc in self.runs:
            for lane in ("hold", "partial", "full"):
                data = review_input(doc, lane)
                self.assertEqual(command("fare", data), doc["answers"][lane])
                data["products"].reverse()
                self.assertEqual(fare.review(**data), doc["answers"][lane])
            old, new = doc["groups"]
            self.assertEqual(
                shop.changed(doc["ids"], new["view"], old["bills"]),
                ["WX-1", "WX-2", "WX-3"],
            )
            old_amounts = shop.amounts(old["bills"])
            replacement = {
                s: r
                for s, r in shop.amounts(new["bills"]).items()
                if s in doc["changed"]
            }
            self.assertEqual(old_amounts | replacement, shop.amounts(doc["control"]))

    def test_quote_lifetime_exact_boundary_and_post_quote_request(self):
        for doc in self.runs:
            data = review_input(doc)
            sku = "WX-1"
            checked = data["entries"][sku]["bill"]["checked_ms"]
            self.assertLessEqual(data["observed_ms"], checked + 1000)
            for delta, status in ((1000, "matched"), (1001, "stale")):
                current = data | {"now_ms": checked + delta}
                self.assertEqual(fare.review(**current)[sku]["status"], status)
            stale = data | {"requested_ms": checked - 1}
            self.assertEqual(command("fare", stale)[sku], {"status": "stale"})
            self.assertEqual(
                fare.review(**(data | {"requested_ms": checked}))[sku]["status"],
                "matched",
            )
            for change in (
                {"observed_ms": data["now_ms"] + 1},
                {"requested_ms": data["observed_ms"] + 1},
            ):
                with self.assertRaises(ValueError):
                    fare.review(**(data | change))

    def test_consent_context_cancellation_and_earlier_expiry(self):
        data = review_input(self.runs[0])
        for field in ("consent", "fresh", "kr_single"):
            for flag in (False, 1, None):
                with self.assertRaises(ValueError):
                    fare.review(**(data | {field: flag}))
        for field, status in (("guard", "cancelled"), ("verified", "expired")):
            changed = copy.deepcopy(data)
            changed["entries"]["WX-1"][field]["status"] = status
            states = fare.review(**changed)
            self.assertEqual(states["WX-1"], {"status": "hold"})
            self.assertEqual(states["WX-2"]["status"], "matched")
        for field, key in (
            ("guard", "until_ms"),
            ("verified", "until_ms"),
            ("verified", "announced_end_ms"),
        ):
            changed = copy.deepcopy(data)
            changed["entries"]["WX-1"][field][key] = data["now_ms"] + 4000
            self.assertEqual(fare.review(**changed)["WX-1"], {"status": "too_late"})

    def test_old_response_body_cannot_attest_origin_freshness(self):
        # The caller has to identify a cached pre-change response. A new clock
        # value alone cannot distinguish it from an unchanged rate.
        for doc in self.runs:
            data = review_input(doc, "hold")
            previous = doc["groups"][0]["view"]
            data["products"] = json.loads(previous["raw"])
            with self.assertRaises(ValueError):
                fare.review(**(data | {"fresh": False}))
            falsely_trusted = fare.review(**data)
            wrong = [
                bill["sku"]
                for bill in doc["control"]
                if falsely_trusted[bill["sku"]]["total"] != bill["total"]
            ]
            self.assertEqual(wrong, doc["changed"])
            data.update(requested_ms=previous["start"], observed_ms=previous["end"])
            self.assertTrue(
                all(r["status"] == "stale" for r in fare.review(**data).values())
            )

    def test_same_total_but_different_item_price_and_delivery(self):
        data = review_input(self.runs[1])
        row = next(r for r in data["products"] if r["sku"] == "WX-1")
        bill = data["entries"]["WX-1"]["bill"]
        row["prices"].update(price=str(bill["total"]), sale_price=str(bill["total"]))
        row["extensions"]["offerwatch_fare"]["kr_guest"] = 0
        self.assertEqual(command("fare", data)["WX-1"], {"status": "price_changed"})
        items = fare.snapshot(data["approved"], json.dumps(data["products"]).encode())
        old = {"WX-1": {"unit": bill["unit"], "fee": bill["fee"]}}
        self.assertEqual(fare.changes(items, old), {"WX-1": "recheck"})

    def test_zero_unknown_missing_and_conflicting_hint(self):
        data = review_input(self.runs[0])
        row = next(r for r in data["products"] if r["sku"] == "WX-1")
        ext = row["extensions"]
        self.assertEqual(ext["offerwatch_fare"]["kr_guest"], 0)
        self.assertEqual(fare.review(**data)["WX-1"]["status"], "matched")
        for missing in ([], {}):
            ext["offerwatch_fare"] = missing
            self.assertEqual(fare.review(**data)["WX-1"], {"status": "no_fare"})
        del ext["offerwatch_fare"]
        self.assertEqual(fare.review(**data)["WX-1"], {"status": "no_fare"})
        ext["offerwatch_fare"] = {"kr_guest": 1}
        self.assertEqual(fare.review(**data)["WX-1"], {"status": "fare_changed"})
        for invalid in (None, True, -1, 100000000000, "0"):
            ext["offerwatch_fare"] = {"kr_guest": invalid}
            with self.assertRaises(ValueError):
                fare.review(**data)
        data["products"].remove(row)
        self.assertEqual(fare.review(**data)["WX-1"], {"status": "unavailable"})

    def test_receipt_view_and_answer_edits_are_rejected(self):
        for path in (
            ("groups", 0, "bills", 0, "fee"),
            ("groups", 1, "entries", "WX-1", "verified", "total"),
            ("control", 0, "total"),
            ("answers", "partial", "WX-1", "total"),
            ("last", "start"),
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                doc = copy.deepcopy(self.runs[0])
                target = doc
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] += 1 if path[0] != "last" else 1000
                live.verify(doc)
        doc = copy.deepcopy(self.runs[1])
        doc["changed"].pop()
        with self.assertRaises(ValueError):
            live.verify(doc)

    def test_reclassifying_frames_even_with_new_summary_fails(self):
        for lane, source, replacement in (
            ("partial", "exact", "wrong"),
            ("price", "wrong", "exact"),
            ("full", "exact", "unknown"),
        ):
            doc = copy.deepcopy(self.runs[0])
            frames = json.loads(zlib.decompress(base64.b64decode(doc["frames"])))
            row = frames["WX-1"][lane]
            trace = row["trace"]
            next(t for t in trace if t[1] == source)[1] = replacement
            row.update(live.screen._summary(trace))
            doc["frames"] = base64.b64encode(
                zlib.compress(json.dumps(frames).encode())
            ).decode()
            with self.subTest(lane=lane), self.assertRaises(ValueError):
                live.verify(doc)

    def test_absent_send_and_forged_duration_are_rejected(self):
        for key, value in (("sends", []), ("ms", 5000)):
            doc = copy.deepcopy(self.runs[1])
            frames = json.loads(zlib.decompress(base64.b64decode(doc["frames"])))
            frames["WX-1"]["partial"][key] = value
            doc["frames"] = base64.b64encode(
                zlib.compress(json.dumps(frames).encode())
            ).decode()
            with self.assertRaises(ValueError):
                live.verify(doc)


class ShopEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(shop.FILE.read_bytes())
        cls.ids = cls.doc["seed"]["ids"]

    def test_all_eight_rounds_against_fresh_hundred_item_quotes(self):
        report = shop.verify(self.doc)
        self.assertEqual(report, self.doc["report"])
        self.assertEqual(len(self.ids), 100)
        previous = {}
        for row, count in zip(
            self.doc["rounds"], (0, 0, 1, 1, 10, 10, 100, 100), strict=True
        ):
            view = row["view"]
            full = {b["sku"]: b["total"] for b in row["full"]["bills"]}
            self.assertEqual(set(full), set(self.ids))
            picked = {b["sku"]: b["total"] for b in row["partial"]["bills"]}
            self.assertEqual(len(picked), count)
            plan = command(
                "fare-plan",
                {
                    "approved": self.ids,
                    "cap": 93000,
                    "previous": previous,
                    "products": json.loads(view["raw"]),
                    "now_ms": view["end"],
                    "consent": True,
                    "fresh": True,
                    "kr_single": True,
                },
            )
            self.assertEqual(plan["order"], sorted(full, key=lambda s: (full[s], s)))
            self.assertEqual(
                {s for s, k in plan["changes"].items() if k == "recheck"}, set(picked)
            )
            if previous:
                last = {s: v["unit"] + v["fee"] for s, v in previous.items()}
                self.assertEqual({s for s in full if last[s] != full[s]}, set(picked))
                self.assertEqual(last | picked, full)
            previous = shop.amounts(row["full"]["bills"])

    def test_threshold_is_helpful_only_for_some_groups(self):
        counts = self.doc["report"]["alternatives"]
        # Reconstruct the best total from actual receipts and independently
        # compare it with the declared threshold, across every contiguous group.
        seen = set()
        limits = range(89000, 99001, 100)
        for row in self.doc["rounds"]:
            level = row["level"]
            if level in seen:
                continue
            seen.add(level)
            stats = counts[str(level)]
            bills = row["full"]["bills"]
            possible = 0
            for left, first in enumerate(bills[:-1]):
                best = first["total"]
                policy = first["unit"] + (4000 if first["unit"] < level else 0)
                for last in bills[left + 1 :]:
                    best = min(best, last["total"])
                    policy = min(
                        policy, last["unit"] + (4000 if last["unit"] < level else 0)
                    )
                    self.assertEqual(policy, best)
                    possible += sum(best <= cap for cap in limits)
            self.assertEqual(stats["possible"], possible)
            self.assertEqual(stats["groups"], 100 * 99 // 2 * 101)
            self.assertEqual(stats["known_policy"], stats["possible"])
            self.assertEqual(stats["fee"], stats["possible"])
        self.assertEqual(counts["96000"]["cheap"], counts["96000"]["fee"])
        self.assertGreater(counts["94100"]["fee"], counts["94100"]["ends"])
        self.assertGreater(counts["94100"]["ends"], counts["94100"]["cheap"])

    def test_equivalent_html_and_json_preserve_ranking(self):
        for row in self.doc["rounds"]:
            raw = row["view"]["raw"].encode()
            items = fare.snapshot(self.ids, raw)
            html = fare.visible(items)
            parsed = fare.read_visible(html, list(self.ids))
            self.assertEqual(items, parsed)
            self.assertEqual(fare.order(items, 93000), fare.order(parsed, 93000))
        for invalid in (
            html[:-1],
            html + html.splitlines(keepends=True)[0],
            html.replace(b"KRW ", b"USD ", 1),
            html.replace(b"KR guest 4000", b"KR guest 04000", 1),
        ):
            with self.assertRaises(ValueError):
                fare.read_visible(invalid, list(self.ids))
        with self.assertRaises(ValueError):
            fare.snapshot(
                self.ids,
                raw.replace(b'"kr_guest":4000', b'"kr_guest":0,"kr_guest":4000', 1),
            )

    def test_non_public_context_and_unresolved_rates_never_mean_free(self):
        for key in ("cookie", "unsupported"):
            items = fare.snapshot(self.ids, self.doc[key]["raw"].encode())
            self.assertEqual(len(items), 100)
            self.assertTrue(all(item["fee"] is None for item in items.values()))
            self.assertEqual(
                len(fare.order(items, 94000)), 0 if key == "cookie" else 100
            )
            with self.assertRaises(ValueError):
                fare.visible(items)

    def test_partial_and_full_evidence_must_match_in_time_and_amount(self):
        for lane in ("partial", "full"):
            for field in ("total", "start"):
                doc = copy.deepcopy(self.doc)
                row = doc["rounds"][2]
                bill = row[lane]["bills"][0]
                bill[field] = (
                    bill["total"] + 1 if field == "total" else row["view"]["end"] - 1
                )
                with self.assertRaises(ValueError):
                    shop.verify(doc)

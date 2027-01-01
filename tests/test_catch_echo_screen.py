"""Offline checks of the saved Woo responses, cart receipts and sampled displays."""

import base64
import hashlib
import json
import unittest
import zlib
from copy import deepcopy
from dataclasses import replace
from unittest.mock import patch

from optional import catch_echo as screen
from optional import catch_echo_scan as scan
from optional import catch_echo_start as start
from tools import offerwatch_catch_echo_private as private


def unpack(value):
    return json.loads(zlib.decompress(base64.b64decode(value, validate=True)))


def pack(obj):
    return base64.b64encode(zlib.compress(json.dumps(obj).encode())).decode()


def image_map(doc):
    # Pin the SKU -> (blank, exact, wrong) assignments as well as the image set.
    raw = json.dumps(doc["templates"], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


class SavedScreens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.six = screen.pair()
        cls.ten = start.pair()
        recorded = json.loads(scan.FILE.read_bytes())
        cls.large = unpack(recorded["data"])
        cls.report = recorded["report"]

    def test_repriced_totals_and_holds(self):
        for doc in self.six:
            self.assertEqual(len(doc["control"]), 6)
            report = doc["report"]
            self.assertEqual(report["score"]["blind"]["wrong"], 3)
            self.assertEqual(report["score"]["hold"]["held"], 6)
            self.assertEqual(report["score"]["recover"]["exact"], 6)
            self.assertEqual(report["score"]["origin"], report["score"]["recover"])
            self.assertLess(report["first_ms"][1], 1000)
            self.assertGreaterEqual(report["visible_ms"][0], 3000)

    def test_new_sales_and_limits(self):
        for doc, expected in zip(self.ten, ([1, 3, 9], [1, 2, 2]), strict=True):
            report = doc["report"]
            self.assertEqual(report["rebuilt"], 10)
            self.assertEqual(report["retained"] + report["new"], 10)
            self.assertEqual([r[2] for r in report["limited"]], expected)
            frames = unpack(doc["frames"])
            for sku in start.SKUS:
                self.assertEqual(
                    bool(frames[sku]["retain"]["sends"]), sku in doc["retain"]
                )
                self.assertEqual(len(frames[sku]["rebuild"]["sends"]), 1)

    def test_saved_reference_image_bindings(self):
        expected = (
            "dd28cdb444657c0df862800f863c33d14d9ca07b10cdad979254a5fe736b2c4e",
            "1feb4e87343e085dfaf70c35ef4b4c8b4ad62293d31f173764f51cf8318919f6",
            "bad69abb49573220bd683874c401e44774a0be0706644835f52648de2e2e10fa",
            "bad69abb49573220bd683874c401e44774a0be0706644835f52648de2e2e10fa",
        )
        for doc, pin in zip(self.six + self.ten, expected, strict=True):
            self.assertEqual(image_map(doc), pin)
            changed = deepcopy(doc)
            mapping = changed["templates"]
            a, b = list(mapping)[:2]
            mapping[a], mapping[b] = mapping[b], mapping[a]
            self.assertNotEqual(image_map(changed), pin)

    def test_reference_image_corruption(self):
        for module, saved in ((screen, self.six[0]), (start, self.ten[0])):
            doc = deepcopy(saved)
            a, b = list(doc["images"])[:2]
            doc["images"][a] = doc["images"][b]
            with self.assertRaises(ValueError):
                module.verify(doc)

    def test_edited_summary_and_duplicate_display(self):
        for module, saved, lane in (
            (screen, self.six[0], "partial"),
            (start, self.ten[0], "rebuild"),
        ):
            for kind in ("summary", "duplicate", "late"):
                doc = deepcopy(saved)
                frames = unpack(doc["frames"])
                row = frames[module.SKUS[0]][lane]
                if kind == "summary":
                    row["ms"] += 1
                elif kind == "duplicate":
                    row["sends"].append(row["sends"][0])
                else:
                    row["sends"][0][0] = row["sends"][0][2] = doc["t"] + 1000
                doc["frames"] = pack(frames)
                with (
                    self.subTest(module=module.__name__, kind=kind),
                    self.assertRaises(ValueError),
                ):
                    module.verify(doc)

    def test_newly_active_sku_not_in_old_lane(self):
        doc = deepcopy(self.ten[0])
        frames = unpack(doc["frames"])
        target = frames[start.SKUS[-1]]
        target["retain"] = target["rebuild"]
        doc["frames"] = pack(frames)
        with self.assertRaises(ValueError):
            start.verify(doc)

    def test_all_saved_http_status_and_origin_body_sizes(self):
        logs = [doc["http"] for doc in self.six] + [doc["log"] for doc in self.ten]
        logs.append(self.large["cold"])
        for case in self.large["cases"]:
            logs.extend(case[k]["log"] for k in ("regular", "rewrite"))
        for log in logs:
            for r in log:
                self.assertEqual(r["status"], 200)
                self.assertIsNone(r["age"])
                self.assertEqual(len(r["origin"]), int(r["state"] != "HIT"))
                for meta in r["origin"]:
                    self.assertEqual(meta["bytes"], len(r["raw"].encode()))
                if r["route"] == "prime":
                    self.assertEqual(r["headers"], {})

    def test_http_replay_rejected_on_recovery(self):
        for module, doc, key in (
            (screen, self.six[0], "http"),
            (start, self.ten[0], "log"),
        ):
            for field in ("raw", "headers", "state"):
                data = deepcopy(doc)
                data[key][2][field] = data[key][1][field]
                with (
                    self.subTest(module=module.__name__, field=field),
                    self.assertRaises(ValueError),
                ):
                    module.verify(data)

    def test_cart_and_authorization_corruption(self):
        for module, doc, path in (
            (screen, self.six[1], ("control", 0, "total")),
            (screen, self.six[0], ("groups", 0, "bills", 0, "fee")),
            (start, self.ten[0], ("oracle", 0, "total")),
            (start, self.ten[1], ("bills", 0, "qty")),
            (start, self.ten[1], ("entries", start.SKUS[0], "guard", "until_ms")),
        ):
            changed = deepcopy(doc)
            row = changed
            for key in path[:-1]:
                row = row[key]
            row[path[-1]] += 1
            with self.subTest(path=path), self.assertRaises(ValueError):
                module.verify(changed)

    def test_large_queue_and_obsolete_items(self):
        self.assertEqual(scan.verify(self.large), self.report)
        for (old, new), report in zip(scan.CASES, self.report, strict=True):
            self.assertEqual(report["retained"], min(old, new))
            self.assertEqual(report["obsolete"], max(0, old - new))
            self.assertEqual(report["new"][-1], max(0, new - old))
            self.assertEqual(report["candidates"], [min(k, new) for k in (1, 10, 100)])

    def test_large_scan_cart_queue_and_request_corruption(self):
        for kind in ("cart", "queue", "request"):
            doc = deepcopy(self.large)
            case = doc["cases"][0]
            if kind == "cart":
                case["bills"][0]["total"] += 1
            elif kind == "queue":
                case["rewrite"]["queue"][0]["check"].clear()
            else:
                log = case["rewrite"]["log"]
                log[4]["headers"] = log[3]["headers"]
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                scan.verify(doc)


class PrivateSubset(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(start.FILE.read_bytes())
        data = self.doc["last"]
        self.read = start.echo.Read(
            scan.STORE,
            tuple(sorted(self.doc["ids"].items())),
            data["start"],
            data["end"],
            data["attempts"],
            data["raw"].encode(),
        )
        self.names = [start.SKUS[0], start.SKUS[-1]]
        self.options = {
            "store": scan.STORE,
            "now_ms": self.doc["now"],
            "consent": True,
            "origin_current": True,
            "kr_single": True,
            "entries": {s: self.doc["entries"][s] for s in self.names},
        }

    def test_only_selected_entries_without_network(self):
        with patch.object(
            start.echo, "read", side_effect=AssertionError("unexpected fetch")
        ):
            results = private.review_selected(self.read, **self.options)
        self.assertEqual(
            results, {s: self.doc["out"]["rebuild"][s] for s in self.names}
        )
        self.assertEqual(len(json.loads(self.read.raw)), 10)

    def test_reject_bad_scope_and_stale_read(self):
        for invalid in (
            {"store": "other"},
            {"entries": {}},
            {"entries": {"unknown": next(iter(self.options["entries"].values()))}},
            {"now_ms": self.read.requested_ms + 1001},
            {"now_ms": self.read.observed_ms - 1},
            {"consent": False},
            {"origin_current": False},
            {"kr_single": False},
        ):
            with self.subTest(keys=list(invalid)), self.assertRaises(ValueError):
                private.review_selected(self.read, **(self.options | invalid))

    def test_cart_and_consent_are_local_to_the_selected_item(self):
        first, second = self.names
        for kind, status in (("revoked", "hold"), ("late_cart", "stale")):
            options = deepcopy(self.options)
            target = options["entries"][first]
            if kind == "revoked":
                target["guard"]["status"] = "cancelled"
            else:
                target["bill"]["checked_ms"] = self.read.requested_ms + 1
            result = private.review_selected(self.read, **options)
            self.assertEqual(result[first], {"status": status})
            self.assertEqual(result[second], self.doc["out"]["rebuild"][second])
        options = deepcopy(self.options)
        options["entries"][first] = options["entries"][second]
        with self.assertRaises(ValueError):
            private.review_selected(self.read, **options)

    def test_http_correlation_required_before_projection(self):
        # review_selected consumes trusted host Reads. It does not issue or authenticate them.
        rows = json.loads(self.read.raw)
        incomplete = [p for p in rows if p["sku"] != start.SKUS[3]]
        token = self.doc["log"][-1]["headers"][start.echo.HEADER]
        self.assertTrue(start.echo.correlated(self.doc["ids"], self.read.raw, token))
        self.assertFalse(
            start.echo.correlated(
                self.doc["ids"], json.dumps(incomplete).encode(), token
            )
        )

    def test_invalid_shipping_field_even_outside_private_selection(self):
        rows = json.loads(self.read.raw)
        target = next(p for p in rows if p["sku"] == start.SKUS[3])
        target["extensions"]["offerwatch_fare"]["kr_guest"] = -1
        changed = replace(self.read, raw=json.dumps(rows).encode())
        with self.assertRaises(ValueError):
            private.review_selected(changed, **self.options)

    def test_selected_shipping_cost_changed_only_for_one_entry(self):
        rows = json.loads(self.read.raw)
        first, second = self.names
        target = next(p for p in rows if p["sku"] == first)
        target["extensions"]["offerwatch_fare"]["kr_guest"] = 0
        changed = replace(self.read, raw=json.dumps(rows).encode())
        result = private.review_selected(changed, **self.options)
        self.assertEqual(result[first]["status"], "fare_changed")
        self.assertEqual(result[second], self.doc["out"]["rebuild"][second])

"""Offline cross-check of the two six-SKU checkout-to-display experiments."""

import base64
import copy
import itertools
import json
import unittest
import zlib
from datetime import datetime

from optional import catch_batch as batch
from optional import catch_batch_review as review

SKUS = tuple(f"WX-{i}" for i in range(1, 7))
LANES = ("before", "price", "visible", "jsonld")
ELIGIBLE = {"WX-1", "WX-2", "WX-6"}


def frames(doc):
    return json.loads(zlib.decompress(base64.b64decode(doc["frames"], validate=True)))


def readings(panel):
    for start, state, deltas in panel["trace"]:
        edges = list(itertools.accumulate(deltas, initial=start))
        for a, b in zip(edges[::2], edges[1::2], strict=True):
            yield a, state, b


class BatchLive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = []
        for path in (batch.FILE, review.REPEAT):
            doc = json.loads(path.read_bytes())
            result = review.verify(doc)
            cls.runs.append((doc, result["live"], result["sweep"]))

    def test_two_separate_runs_and_calibrations(self):
        one, two = (d for d, *_ in self.runs)
        self.assertLess(one["end_jobs"][-1]["at"], two["jobs"][0]["at"])
        self.assertNotEqual(one["frames"], two["frames"])
        reference = json.loads(batch.prev.FILE.read_bytes())["templates"]
        self.assertEqual(
            len({v for row in reference.values() for v in row.values()}), 13
        )
        for doc, *_ in self.runs:
            self.assertEqual(doc["templates"], reference)
            self.assertEqual(doc["before"], doc["after"])
            self.assertEqual(doc["before"], {"orders": 0, "sessions": 1})
            self.assertEqual(doc["versions"]["timezone"], "Asia/Seoul")
            self.assertEqual(doc["versions"]["woocommerce"], "11.4.1")

    def test_checkout_and_post_edit_offer(self):
        for d, live, _ in self.runs:
            t = d["t"]
            products = {r["sku"]: r for r in json.loads(d["raw"])}
            eligible = []
            for i, sku in enumerate(SKUS):
                old, new = d["bills"][i], d["control"][i]
                self.assertTrue(
                    d["observed"] <= old["start"] <= old["end"] < d["changed"]
                )
                self.assertTrue(
                    d["changed"] <= d["stamp"] <= new["start"] <= new["end"] < t + 2000
                )
                unit = 95000 - i * 1000
                self.assertEqual(products[sku]["prices"]["price"], str(unit))
                current = {"WX-3": 120000, "WX-5": 89000}.get(sku, unit)
                expiry = {"WX-3": None, "WX-4": t + 2000}.get(sku, t + 10000)
                for bill, view, price, end in (
                    (old, d["before_view"][i], unit, t + 10000),
                    (new, d["after_view"][i], current, expiry),
                ):
                    self.assertEqual(
                        (
                            bill["sku"],
                            bill["qty"],
                            bill["unit"],
                            bill["fee"],
                            bill["total"],
                        ),
                        (sku, 1, price, 4000, price + 4000),
                    )
                    product = json.loads(
                        view["script"].split(">", 1)[1].split("<", 1)[0]
                    )
                    [offer] = product["offers"]
                    self.assertEqual(
                        (product["sku"], int(offer["price"])), (sku, price)
                    )
                    self.assertEqual(
                        int(offer["priceSpecification"][-1]["price"]), 120000
                    )
                    if end is None:
                        self.assertNotIn("validThrough", offer)
                        self.assertNotIn("<ins", view["html"])
                        self.assertNotIn("<del", view["html"])
                        self.assertEqual(view["html"].count("<bdi>"), 1)
                    else:
                        close = datetime.fromisoformat(offer["validThrough"])
                        self.assertIsNotNone(close.tzinfo)
                        self.assertEqual(int(close.timestamp()) * 1000, end)
                if (
                    new["on_sale"]
                    and new["total"] == old["total"] <= 100000
                    and expiry > t + 3000
                ):
                    eligible.append(sku)
            self.assertEqual(set(eligible), ELIGIBLE)
            self.assertEqual(eligible, live["eligible"])
            self.assertLessEqual(d["short_jobs"][0]["at"], d["closed"]["start"])
            self.assertEqual(
                (d["closed"]["sku"], d["closed"]["total"]), ("WX-4", 124000)
            )

    def test_reasons_for_holds_and_wrong_displays(self):
        expected = {
            "WX-1": ("matched", "matched", "matched"),
            "WX-2": ("no_time", "no_time", "matched"),
            "WX-3": ("matched", "no_discount", "no_discount"),
            "WX-4": ("matched", "matched", "too_late"),
            "WX-5": ("matched", "price_changed", "price_changed"),
            "WX-6": ("no_time", "no_time", "matched"),
        }
        for doc, *_ in self.runs:
            screens = frames(doc)
            for sku, (before, price, timed) in expected.items():
                decisions = doc["decisions"][sku]["answers"]
                for lane, answer in zip(
                    LANES, (before, price, timed, timed), strict=True
                ):
                    self.assertEqual(decisions[lane], answer)
                    self.assertEqual(
                        len(screens[sku][lane]["sends"]), int(answer == "matched")
                    )

    def test_reconstruct_all_panels_from_retained_sample_intervals(self):
        captured = []
        for doc, live, _ in self.runs:
            t = doc["t"]
            screens = frames(doc)
            self.assertEqual(set(screens), set(SKUS))
            first, duration, gaps = [], [], []
            report = {name: {"good": [], "bad": []} for name in LANES}
            previous = doc["stamp"]
            total = 0
            for i, sku in enumerate(SKUS):
                panels = screens[sku]
                self.assertEqual(set(panels), set(LANES))
                lanes = [list(readings(panels[k])) for k in LANES]
                for cycle in zip(*lanes, strict=True):
                    self.assertTrue(
                        all(
                            left[2] <= right[0]
                            for left, right in itertools.pairwise(cycle)
                        )
                    )
                for lane, rows in zip(LANES, lanes, strict=True):
                    panel = panels[lane]
                    self.assertEqual(len(rows), panel["samples"])
                    total += len(rows)
                    self.assertLessEqual(rows[0][2], t)
                    self.assertGreaterEqual(rows[-1][0], t + 5050)
                    gaps.extend(b[2] - a[0] for a, b in itertools.pairwise(rows))
                    kinds = [
                        state for state, _ in itertools.groupby(row[1] for row in rows)
                    ]
                    if not panel["sends"]:
                        self.assertEqual(kinds, ["blank"])
                        continue
                    self.assertEqual(kinds, ["blank", "exact", "blank"])
                    [(start, _, stop)] = panel["sends"]
                    self.assertTrue(previous <= start <= stop)
                    previous = stop
                    on = [r for r in rows if r[1] == "exact"]
                    begin = on[0][2]
                    clear = next(
                        b for a, state, b in rows if a >= begin and state == "blank"
                    )
                    self.assertTrue(
                        doc["decisions"][sku]["entry"]["now_ms"] <= start <= begin
                    )
                    self.assertLess(clear, t + 5000)
                    first.append(begin - t)
                    duration.append(on[-1][0] - begin)
                    current = doc["control"][i]
                    good = (
                        current["on_sale"]
                        and current["total"] == doc["bills"][i]["total"]
                        and clear < doc["after_view"][i]["end"] * 1000
                    )
                    report[lane]["good" if good else "bad"].append(sku)
            self.assertLessEqual(previous, min(r["start"] for r in doc["control"]))
            self.assertEqual(report, live["report"])
            self.assertEqual(
                [
                    (
                        len(report[k]["good"]),
                        len(report[k]["bad"]),
                        len(ELIGIBLE - set(report[k]["good"])),
                    )
                    for k in LANES
                ],
                [(1, 3, 2), (1, 1, 2), (3, 0, 0), (3, 0, 0)],
            )
            self.assertEqual(len(first), 12)
            self.assertGreaterEqual(min(duration), 3000)
            self.assertLessEqual(max(gaps), 100)
            self.assertEqual(live["first"], [min(first), max(first)])
            self.assertEqual(live["ms"], [min(duration), max(duration)])
            self.assertEqual(live["max_gap"], max(gaps))
            captured.append(total)
        self.assertEqual(captured, [15632, 16048])

    def test_64_announcement_subsets_are_a_simulation(self):
        totals = {k: {"good": 0, "bad": 0, "miss": 0} for k in LANES}
        for flags in itertools.product((False, True), repeat=6):
            known = set(itertools.compress(SKUS, flags))
            for lane, shown in zip(
                LANES,
                (known, known - {"WX-3", "WX-5"}, ELIGIBLE, ELIGIBLE),
                strict=True,
            ):
                totals[lane]["good"] += len(shown & ELIGIBLE)
                totals[lane]["bad"] += len(shown - ELIGIBLE)
                totals[lane]["miss"] += len(ELIGIBLE - shown)
        for _, _, sweep in self.runs:
            self.assertEqual(sweep, totals)

    def test_reject_changed_receipts_and_deadlines(self):
        source = self.runs[0][0]
        for path, value in (
            (("bills", 2, "total"), 124000),
            (("control", 4, "total"), 95000),
            (("after_view", 3, "end"), source["before_view"][3]["end"]),
            (("after_view", 3, "script"), source["before_view"][3]["script"]),
            (
                ("after_view", 3, "script"),
                source["after_view"][3]["script"].replace('"120000"', '"120001"'),
            ),
            (("after_view", 4, "html"), source["before_view"][4]["html"]),
            (("after_view", 2, "sale"), True),
            (("short_jobs", 0, "due_ms"), source["t"] + 10000),
            (("decisions", "WX-4", "answers", "visible"), "matched"),
            (
                ("decisions", "WX-2", "entry", "verified", "announced_end_ms"),
                source["t"] + 10000,
            ),
            (("closed", "total"), 96000),
            (("after", "orders"), 1),
        ):
            doc = copy.deepcopy(source)
            parent = doc
            for key in path[:-1]:
                parent = parent[key]
            self.assertNotEqual(parent[path[-1]], value)
            parent[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                review.verify(doc)

    def test_reject_bad_display_evidence_even_with_refreshed_summaries(self):
        for kind in (
            "labels",
            "wrong",
            "short",
            "swap",
            "cycle",
            "late",
            "control",
            "silent",
            "extra",
            "count",
            "duplicate",
        ):
            doc = copy.deepcopy(self.runs[0][0])
            panels = frames(doc)
            board = panels["WX-1"]
            panel = board["jsonld"]
            if kind == "labels":
                images = doc["templates"]["WX-1"]
                images["exact"], images["wrong"] = images["wrong"], images["exact"]
            elif kind == "wrong":
                panel["trace"][1][1] = "wrong"
            elif kind == "short":
                cutoff = panel["first"] + 2900
                panel["trace"] = batch.screen._runs(
                    (a, state if a < cutoff else "blank", b)
                    for a, state, b in readings(panel)
                )
            elif kind == "swap":
                board["before"], board["price"] = board["price"], board["before"]
            elif kind == "cycle":
                # Keep all readings, but move the final lane of the first cycle ahead of the first.
                panel["trace"][0][0] -= 5
                panel["trace"][0][2][1] += 5
            elif kind == "late":
                panel["sends"][0][2] = doc["t"] + 4400
            elif kind == "control":
                last_send = panels["WX-6"]["jsonld"]["sends"][0]
                last_send[2] = min(b["start"] for b in doc["control"]) + 1
            elif kind == "silent":
                panels["WX-2"]["visible"] = panels["WX-2"]["price"]
            elif kind == "extra":
                panels["WX-2"]["price"] = panels["WX-2"]["visible"]
            elif kind == "count":
                del panel["trace"][0][2][-2:]
            else:
                panel["sends"] *= 2
            panel.update(batch.screen._summary(panel["trace"]))
            doc["frames"] = base64.b64encode(
                zlib.compress(json.dumps(panels).encode())
            ).decode()
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                review.verify(doc)

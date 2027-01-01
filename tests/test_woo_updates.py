"""Offline audit of the original 10 × 8 WooCommerce notice panel.

Use observed request traces, reference carts and classified frames. The archive
does not contain response bodies (only sizes and the body control's digest),
display identifiers, pixel images or the feed reader executable.
"""

import json
import unittest
from collections import Counter
from itertools import pairwise

from optional.native_display import PANEL
from optional.woo import screen, updates
from pilot.display import grade

KEYS = "abcdefgh"
DUE = (0, 2000, 4000, 6500, 9300)
CASES = (
    "price",
    "shipping",
    "repeat",
    "stale_first",
    "stale_all",
    "early",
    "noise",
    "competing",
    "near_miss",
    "revoked",
)
PROBES = (
    "/feed",
    "/feed/",
    "/rss",
    "/rss/",
    "/feed.xml",
    "/rss.xml",
    "/atom.xml",
    "/index.xml",
)
# Frozen sizes for this capture's single-digit revisions and five-digit ports.
HTML = dict(zip(KEYS, (326, 554, 390, 390, 390, 327, 392, 326), strict=True))
FEED = {"c": 532, "d": 533, "e": 534, "g": 588}


def stages(trial):
    """Return all visits, including the earlier synthetic article in 'repeat'."""
    if trial["prehistory"]:
        yield -2, trial["prehistory"], 1, 100000
    first = trial["first"]
    yield -1, trial["initial_scan"], first["serial"], first["price"]
    for i, row in enumerate(trial["rows"]):
        item = row["published"]
        yield i, row["scans"], item["serial"], item["price"]


def requests_for(key, discovery, price, competing, noise):
    """Expected server requests and statuses, independent of the CLI wrapper."""
    short = int(price == 99999)
    size = HTML[key] - short * (2 if key == "b" else 1) + 66 * competing + 8 * noise
    page = [f"/{key}/", 200, size]
    if key == "h":
        return "body", [page]
    front = [page] if discovery else []
    if competing:
        return "RSS", [*front, ["/news.xml", 200, 532]]
    if key in FEED:
        name = "atom.xml" if key == "g" else "rss.xml"
        return "RSS", [*front, [f"/{key}/{name}", 200, FEED[key] - short]]
    return "HTML", [page, *[[p, 404, 0] for p in PROBES], page]


class WooUpdates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(updates.REPORT.read_bytes())
        cls.trials = cls.report["trials"]

    def test_primary_panel_and_controller_clock(self):
        d = self.report
        self.assertEqual(d["blogwatcher"], "0.0.4")
        self.assertEqual(d["module_sum"], updates.SUM)
        self.assertRegex(d["binary_sha256"], "^[0-9a-f]{64}$")
        self.assertEqual(d["versions"]["woocommerce"], "11.4.1")
        self.assertEqual(d["versions"]["wordpress"], "7.2")
        self.assertEqual(d["orders"], 0)
        self.assertEqual(updates.CASES, CASES)
        labels = (
            "plain",
            "jsonld",
            "product",
            "guid",
            "event",
            "html_event",
            "atom",
            "body",
        )
        self.assertEqual(d["lanes"], dict(zip(KEYS, labels, strict=True)))
        self.assertEqual(tuple(t["case"] for t in self.trials), CASES)
        self.assertEqual(updates.TICKS, DUE)
        stop = 0
        for index, t in enumerate(self.trials):
            rot = index % 8
            self.assertEqual(t["order"], KEYS[rot:] + KEYS[:rot])
            self.assertEqual(t["initial"][2:], [140000, 0, 10000])
            self.assertLess(stop, t["initial"][0])
            self.assertLess(t["initial"][0], t["initial"][1])
            self.assertEqual(t["prehistory"] is not None, t["case"] == "repeat")
            self.assertLess(t["enrolled"], t["ready"])
            self.assertEqual(t["base"], (t["ready"] // 1000 + 2) * 1000)
            self.assertEqual(t["end"], t["base"] + DUE[-1])
            self.assertEqual(len(t["rows"]), len(DUE))
            stop = t["initial"][1]
            for i, scans, _, _ in stages(t):
                self.assertEqual(set(scans), set(KEYS))
                order = t["order"]
                if i >= 0:
                    row = t["rows"][i]
                    self.assertLessEqual(stop, row["from"])
                    self.assertLessEqual(t["base"] + DUE[i], row["from"])
                    self.assertLess(row["from"], t["base"] + DUE[i] + 100)
                    self.assertLessEqual(row["from"], row["changed"])
                    stop = row["changed"]
                    if i % 2:
                        order = order[::-1]
                for key in order:
                    scan = scans[key]
                    self.assertLessEqual(stop, scan["start"])
                    self.assertLessEqual(scan["start"], scan["end"])
                    stop = scan["end"]
                if i < 0:
                    self.assertLessEqual(stop, t["enrolled"])
                else:
                    self.assertLessEqual(stop, row["to"])
                    stop = row["to"]

    def test_independent_checkout_truth_and_immutable_publications(self):
        for t in self.trials:
            case = t["case"]
            prior = t["first"]
            self.assertEqual(prior["price"], 150000)
            self.assertEqual(prior["serial"], 2 if case == "repeat" else 1)
            self.assertEqual(prior["sku"], "UTC")
            self.assertEqual(
                prior["terms"],
                {"before_coupon": case != "shipping", "minimum": 100000, "fee": 15000},
            )
            self.assertLessEqual(t["initial"][1] // 1000, prior["published"])
            self.assertLessEqual(
                prior["published"],
                min(s["start"] for s in t["initial_scan"].values()) // 1000,
            )
            for i, row in enumerate(t["rows"]):
                sale = 2 <= i < 4 or (case == "shipping" and i < 2)
                price = (99999 if case == "near_miss" else 100000) if sale else 150000
                before = case != "shipping" or i >= 2
                terms = {"before_coupon": before, "fee": 15000, "minimum": 100000}
                self.assertEqual(row["observed"], [price, terms])
                fee = 0 if (price if before else price - 10000) >= 100000 else 15000
                oracle = row["oracle"]
                self.assertEqual(oracle[2:], [price - 10000 + fee, fee, 10000])
                self.assertLessEqual(row["changed"], oracle[0])
                self.assertLess(oracle[0], oracle[1])
                self.assertLessEqual(oracle[1], row["to"])
                if case == "early" and i == 1:
                    price = 100000
                if (
                    i == 2
                    and case == "stale_first"
                    or i in (2, 3)
                    and case == "stale_all"
                ):
                    price = 150000
                item = row["published"]
                if (price, terms) == (prior["price"], prior["terms"]):
                    self.assertEqual(item, prior)
                else:
                    when = item["published"]
                    self.assertLessEqual(row["changed"] // 1000, when)
                    self.assertLessEqual(
                        when, min(s["start"] for s in row["scans"].values()) // 1000
                    )
                    self.assertEqual(
                        item,
                        {
                            "price": price,
                            "terms": terms,
                            "sku": "UTC",
                            "serial": prior["serial"] + 1,
                            "published": when,
                        },
                    )
                prior = item
            if case == "revoked":
                self.assertLessEqual(t["rows"][1]["from"], t["revoked"])
                self.assertLessEqual(t["revoked"], t["rows"][1]["changed"])
                self.assertLess(t["revoked"], t["rows"][2]["from"])
            else:
                self.assertIsNone(t["revoked"])
            self.assertEqual(t["eligible"], case not in ("revoked", "near_miss"))

    def test_discovery_requests_retry_costs_and_deduplication(self):
        status, calls, new = Counter(), Counter(), Counter()
        for t in self.trials:
            seen = {k: set() for k in KEYS}
            previous_body = last_revision = None
            fingerprints = {}
            competing = t["case"] == "competing"
            for idx, (i, scans, revision, price) in enumerate(stages(t)):
                noise = t["case"] == "noise" and i >= 0
                for k, scan in scans.items():
                    source, expected = requests_for(
                        k, idx == 0, price, competing, noise
                    )
                    self.assertEqual(scan["source"], source)
                    self.assertEqual(scan["http"], expected)
                    status.update(s for _, s, _ in scan["http"])
                    if i >= 0:
                        calls[k] += len(scan["http"])
                        new[k] += scan["new"]
                    if k == "h":
                        current = scan["seen"]
                        self.assertRegex(current, "^[0-9a-f]{64}$")
                        self.assertEqual(scan["new"], int(current != previous_body))
                        self.assertEqual(
                            scan["new"],
                            int(
                                idx == 0 or revision != last_revision or noise and i < 2
                            ),
                        )
                        # The body monitor ignores revision numbers. Same public
                        # price, shipping basis and menu must restore the same bytes.
                        terms = (
                            t["rows"][i]["published"]["terms"]
                            if i >= 0
                            else t["first"]["terms"]
                        )
                        signature = (
                            price,
                            terms["before_coupon"],
                            min(i + 1, 2) if noise else 0,
                        )
                        self.assertEqual(
                            fingerprints.setdefault(signature, current), current
                        )
                        previous_body = current
                    else:
                        changing = k in "efg" and not competing
                        link = f"events/{revision}.html" if changing else "product.html"
                        fresh = link not in seen[k]
                        self.assertEqual(scan["seen"], link if fresh else None)
                        self.assertEqual(scan["new"], int(fresh))
                        seen[k].add(link)
                last_revision = revision
            self.assertEqual(len(set(fingerprints.values())), len(fingerprints))
            if t["case"] == "repeat":
                self.assertEqual(
                    t["prehistory"]["h"]["seen"], t["rows"][2]["scans"]["h"]["seen"]
                )
        self.assertEqual(status, Counter({200: 696, 404: 1320}))
        self.assertEqual([calls[k] for k in KEYS], [455, 455, 50, 50, 50, 455, 50, 50])
        self.assertEqual([new[k] for k in KEYS], [0, 0, 0, 0, 17, 17, 17, 21])

    def test_revocation_stops_personal_work_but_public_observers_continue(self):
        revoked = self.trials[-1]
        after = [
            s
            for row in revoked["rows"]
            for s in row["scans"].values()
            if s["start"] >= revoked["revoked"]
        ]
        self.assertEqual(len(after), 4 * len(KEYS))
        self.assertEqual(sum(len(s["http"]) for s in after), 140)
        self.assertEqual(sum(s["new"] for s in after), 8)
        self.assertTrue(all(not row["carts"] for row in revoked["rows"]))
        self.assertTrue(all(not row["receipts"] for row in revoked["rows"]))

    def test_quote_selection_receipt_and_issue_budget(self):
        checks, late = Counter(), Counter()
        for t in self.trials:
            done, used = set(), Counter()
            for row in t["rows"]:
                last = max(s["end"] for s in row["scans"].values())
                approved = t["revoked"] is None or last < t["revoked"]
                expected = {
                    k
                    for k in KEYS
                    if approved
                    and used[k] < 2
                    and k not in done
                    and row["scans"][k]["new"]
                }
                self.assertEqual(set(row["carts"]), expected)
                for k, cart in row["carts"].items():
                    used[k] += 1
                    checks[k] += 1
                    late[k] += int(cart[0] >= t["end"])
                    self.assertLessEqual(last, cart[0])
                    self.assertLess(cart[0], cart[1])
                    self.assertLessEqual(cart[1], row["to"])
                    self.assertEqual(cart[2:], row["oracle"][2:])
                hits = {k for k, c in row["carts"].items() if c[2] <= 100000}
                self.assertEqual(set(row["receipts"]), hits)
                self.assertEqual(set(row["issued"]), hits)
                for key in hits:
                    at, duration = row["issued"][key]
                    item = row["receipts"][key]
                    self.assertEqual(item["sku"], "UTC")
                    self.assertEqual(item["total"], 90000)
                    returned = max(c[1] for c in row["carts"].values())
                    self.assertLessEqual(returned, at)
                    self.assertLessEqual(returned // 1000, item["received"])
                    self.assertLessEqual(item["received"], at // 1000)
                    self.assertLessEqual(at, row["to"])
                    self.assertEqual(duration, min(750, t["end"] - at - 150))
                    self.assertGreaterEqual(duration, 350)
                    self.assertEqual(t["screens"][key]["requested_ms"], at - t["base"])
                done.update(hits)
            self.assertEqual(
                done,
                {k for k, s in t["screens"].items() if s["requested_ms"] is not None},
            )
        self.assertEqual(checks, Counter(e=10, f=10, g=10, h=12))
        self.assertEqual(late, Counter(e=2, f=2, g=2, h=2))

    def test_frame_rerating_and_paired_wins_losses(self):
        self.assertIn("UTC", PANEL["woo_exact"][0])
        self.assertIn("90,000원", PANEL["woo_exact"][1])
        self.assertIn("90,001원", PANEL["woo_wrong"][1])
        outcomes = Counter()
        wins = {k: set() for k in KEYS}
        for t in self.trials:
            start = t["rows"][2]["changed"] - t["base"]
            end = t["end"] - t["base"]
            self.assertEqual(set(t["screens"]), set(KEYS))
            for k, capture in t["screens"].items():
                data = capture["samples"]
                score = screen.inspect(
                    data, start=start, end=end, eligible=t["eligible"]
                )
                self.assertEqual(score, capture["score"])
                # Recheck price and permission endpoints separately.
                frames = screen.decode(data)
                independent = grade(
                    samples=frames,
                    start=start,
                    end=end,
                    revoked=t["revoked"] - t["base"] if t["revoked"] else None,
                    eligible=t["rows"][2]["oracle"][2] <= 100000,
                )
                self.assertEqual(independent["outcome"], score["outcome"])
                self.assertTrue(score["coverage"])
                self.assertEqual(score["flags"], [])
                self.assertLess(frames[0][0], 0)
                self.assertGreater(frames[-1][0], end)
                self.assertTrue(
                    all(0 < b - a <= 100 for (a, _), (b, _) in pairwise(frames))
                )
                outcomes[score["outcome"]] += 1
                request = capture["requested_ms"]
                exact = [tm for tm, state in frames if state == "exact"]
                if request is None:
                    self.assertFalse(exact)
                    self.assertEqual(
                        score["outcome"], "miss" if t["eligible"] else "quiet"
                    )
                    continue
                self.assertTrue(score["confirmed"])
                self.assertLess(start, request)
                self.assertLessEqual(request, exact[0])
                self.assertLess(exact[-1], end)
                self.assertEqual(
                    [s for _, s in data["states"]], ["blank", "exact", "blank"]
                )
                self.assertEqual(score["brackets"][0]["by"], exact[0])
                self.assertEqual(score["brackets"][0]["last"], exact[-1])
                wins[k].add(t["case"])
        self.assertEqual(outcomes, Counter(hit=20, miss=44, quiet=16))
        common = {"price", "shipping", "repeat", "stale_first"}
        for k in "abcd":
            self.assertEqual(wins[k], set())
        for k in "efg":
            self.assertEqual(wins[k], common | {"noise"})
        self.assertEqual(wins["h"], common | {"competing"})

    def test_receipt_is_insufficient_for_a_confirmed_appearance(self):
        # Keep a real successful trace and perturb only its observation evidence.
        trial = self.trials[0]
        start = trial["rows"][2]["changed"] - trial["base"]
        end = trial["end"] - trial["base"]
        samples = screen.decode(trial["screens"]["e"]["samples"])
        visible = [i for i, (_, state) in enumerate(samples) if state == "exact"]
        first, last = visible[0], visible[-1]
        self.assertIn("e", trial["rows"][2]["receipts"])
        for change, flag in (
            ("unknown", "unknown_pixels"),
            ("wrong", "incorrect"),
            ("blank", "duplicate"),
        ):
            altered = samples.copy()
            pos = (first + last) // 2
            altered[pos] = [samples[pos][0], change]
            result = screen.inspect(screen.encode(altered), start=start, end=end)
            self.assertFalse(result["confirmed"])
            self.assertIn(flag, result["flags"])
        expired = screen.inspect(
            screen.encode(samples), start=start, end=samples[last][0]
        )
        self.assertFalse(expired["confirmed"])
        self.assertIn("visible_at_or_after_end", expired["flags"])
        gap = screen.inspect(
            screen.encode(samples[: first - 6] + samples[first:]), start=start, end=end
        )
        self.assertFalse(gap["confirmed"])
        self.assertIn("gap", gap["flags"])

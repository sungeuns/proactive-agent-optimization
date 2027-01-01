"""Audit the archived 100-product sweep without a server, shop or display."""

import gzip
import json
import unittest
from copy import deepcopy

from optional.woo.screen import decode
from optional.woo.sweep_trial import REPORT
from pilot.display import grade

KEYS = ("item", "item_data", "grid", "grid_data", "api", "clock", "stable", "unlimited")
SLOTS = (4, 1, 8, 3, 5, 0, 9, 6, 2, 7)
STEP = 2400


def lengths(path, conditional, status, observed, until, size):
    # Reconstruct byte counts. The archive retains lengths, not raw lines or
    # literal validators. Port and date values stand in for equal-width fields.
    token = '"' + "0" * 64 + '"'
    request = [
        f"GET {path} HTTP/1.1",
        "Host: 127.0.0.1:12345",
        "Accept-Encoding: gzip",
    ]
    if conditional:
        request.append("If-None-Match: " + token)
    response = [
        "HTTP/1.1 200 OK" if status == 200 else "HTTP/1.1 304 Not Modified",
        "Date: Tue, 01 Jan 2030 00:00:00 GMT",
        "Cache-Control: no-cache",
        "ETag: " + token,
        f"X-Observed: {observed}",
        f"X-Until: {until}",
    ]
    if status == 200:
        media = (
            "text/html" if path.startswith(("/item", "/grid")) else "application/json"
        )
        response.extend(
            [
                f"Content-Type: {media}",
                "Content-Encoding: gzip",
                f"Content-Length: {size}",
            ]
        )
    return [len("\r\n".join(lines) + "\r\n\r\n") for lines in (request, response)]


def compressed_size(ids, source, clock):
    items = [[ident, f"OW-{i:03}", 150000, 1] for i, ident in enumerate(ids)]
    items[-1][1:3] = ["UTC", source["amount"]]
    if clock:
        doc = {
            "format": "ow-lab/1",
            "currency": "KRW",
            "market": "lab-kr",
            "observed": source["observed"],
            "until": source["until"],
            "items": items,
        }
    else:
        doc = {"market": "lab-kr", "currency": "KRW", "items": items}
    return len(
        gzip.compress(
            json.dumps(doc, separators=(",", ":")).encode(), compresslevel=6, mtime=0
        )
    )


def checkout(price):
    shipping = 15000 if price < 100000 else 0
    return {
        "status": "ready",
        "sku": "UTC",
        "currency": "KRW",
        "decimals": 0,
        "count": 1,
        "coupon_applied": True,
        "discount": 10000,
        "tax": 0,
        "shipping": shipping,
        "total": price - 10000 + shipping,
    }


class SweepEvidence(unittest.TestCase):
    def check_scan(self, ids, key, scan, offset, step, source, cache, sizes):
        start, end = scan["from"], scan["to"]
        observed, until = source["observed"], source["until"]
        expiry = 1000 * min(observed + 2, until)
        self.assertGreaterEqual(start, observed * 1000)
        # There are no per-GET clocks, so only unambiguous batches can be audited.
        self.assertTrue(end < expiry or start >= expiry)
        fresh = end < expiry
        if key in ("item", "item_data"):
            indices = [(offset + i) % 100 for i in range(step * 10, step * 10 + 10)]
            paths = [f"/{key}/{i:02}" for i in indices]
        else:
            indices = range(100)
            paths = (
                [f"/item/{i:02}" for i in indices]
                if key == "unlimited"
                else ["/" + key]
            )
        self.assertEqual(len(scan["http"]), len(paths))
        price = source["amount"]
        for path, record in zip(paths, scan["http"], strict=True):
            # Each reader owns a URL-scoped cache. Only UTC can change prices.
            value = (
                price
                if not path.startswith("/item") or path.endswith("/99")
                else 150000
            )
            identity = (value, observed, until) if key == "clock" else (value,)
            prior = cache.get((key, path))
            status = 304 if prior == identity else 200
            cache[key, path] = identity
            code, request, header, size = record
            self.assertEqual(code, status)
            self.assertEqual(
                [request, header],
                lengths(path, prior is not None, status, observed, until, size),
            )
            if status == 304:
                self.assertEqual(size, 0)
            else:
                self.assertTrue(0 < size <= 512000)
                if key in ("clock", "stable"):
                    self.assertEqual(size, compressed_size(ids, source, key == "clock"))
                self.assertEqual(sizes.setdefault((path, identity), size), size)
        self.assertEqual(scan["got"], len(indices) if fresh else 0)
        candidate = fresh and 99 in indices and price <= 110000
        self.assertEqual(scan["candidates"], ["UTC"] if candidate else [])
        return candidate

    def check_quote(self, quote, price, lo, hi):
        data, times = quote
        expected = checkout(price)
        self.assertEqual(data, expected)
        self.assertTrue(lo <= times[0] <= times[1] <= hi)
        self.assertEqual(times[2:], [expected["total"], expected["shipping"], 10000])

    def check_trial(self, t, ids, sizes=None):
        kind, slot = t["spec"]
        base = t["base"]
        self.assertEqual(base % 1000, 0)
        self.assertEqual(t["offset"], 95 - 10 * slot)
        self.assertTrue(t["initial"][0] <= t["initial"][1] < base)
        self.assertEqual(t["initial"][2:], [140000, 0, 10000])
        self.assertEqual(len(t["rounds"]), 5)
        self.assertEqual(set(t["receipts"]), set(KEYS))
        self.assertEqual(set(t["screens"]), set(KEYS))
        if kind != "revoke":
            self.assertIsNone(t["withdrawn"])
        sent = {}
        evaluated = set()
        cache = {}
        if sizes is None:
            sizes = {}
        for i, r in enumerate(t["rounds"]):
            lo = base + STEP * i
            done = r["done"]
            self.assertTrue(lo <= done < lo + STEP)
            price = (99999 if kind == "fee" else 100000) if i in (2, 3) else 150000
            if i in (2, 4):
                before, after, amount = r["change"]
                self.assertEqual(amount, price)
                self.assertTrue(lo <= before <= after <= done)
                if i == 2 and kind == "revoke":
                    self.assertTrue(lo <= t["withdrawn"] <= before)
                lo = after
            else:
                self.assertIsNone(r["change"])
            src = r["source"]
            self.assertTrue(lo <= src["from"] <= src["built"] <= src["to"] <= done)
            self.assertTrue(
                src["from"] // 1000 <= src["observed"] <= src["built"] // 1000
            )
            self.assertEqual(src["until"], src["observed"] + 30)
            self.assertEqual(src["amount"], price)
            self.assertEqual(len(src["sql"]), 2)
            self.assertTrue(all(type(x) is int and x > 0 for x in src["sql"]))
            delayed = (kind == "late" and i == 2) or (
                kind == "blackout" and i in (2, 3)
            )
            edition = 1 if delayed else i
            self.assertEqual(r["edition"], edition)
            source = t["rounds"][edition]["source"]
            self.assertEqual(set(r["scans"]), set(KEYS))
            earliest = min(s["from"] for s in r["scans"].values())
            latest = max(s["to"] for s in r["scans"].values())
            self.check_quote(r["ref"], price, lo, earliest)
            wanted = {}
            for key, scan in r["scans"].items():
                self.assertTrue(src["to"] <= scan["from"] <= scan["to"] <= done)
                candidate = self.check_scan(
                    ids, key, scan, t["offset"], i, source, cache, sizes
                )
                if candidate and key not in sent and kind != "revoke":
                    wanted[key] = "UTC"
            self.assertEqual(r["wanted"], wanted)
            self.assertEqual(set(r["carts"]), set(wanted))
            self.assertEqual(set(r["decisions"]), set(wanted))
            recorded = checkout(price)["total"] <= 100000
            self.assertEqual(set(r["sent"]), set(wanted) if recorded else set())
            if wanted:
                first = min(when for _, when in r["decisions"].values())
                last = max(when for _, when in r["decisions"].values())
                self.assertLessEqual(last, done)
                for key in wanted:
                    cart = r["carts"][key]
                    self.check_quote(cart, price, latest, first)
                    value, at = r["decisions"][key]
                    self.assertLess(at - cart[1][0], 2000)
                    # Both fee rounds use event_id="cart". The second identical
                    # quote is a duplicate, not an independent negative decision.
                    if key in evaluated:
                        self.assertEqual(kind, "fee")
                        self.assertEqual(value, "duplicate")
                    else:
                        self.assertEqual(
                            value, "recorded" if recorded else "ineligible"
                        )
                    evaluated.add(key)
                    if recorded:
                        self.assertTrue(last <= r["sent"][key] <= done)
                        sent[key] = r["sent"][key] - base
        start = t["rounds"][2]["change"][1] - base
        end = t["rounds"][4]["change"][0] - base
        for key in KEYS:
            self.assertEqual(
                t["receipts"][key], [["UTC", 90000]] if key in sent else []
            )
            screen = t["screens"][key]
            self.assertEqual(screen["requested_ms"], sent.get(key))
            frames = decode(screen["samples"])
            self.assertLess(frames[0][0], 0)
            self.assertGreaterEqual(frames[-1][0], end)
            for when, state in frames:
                if state in ("exact", "wrong"):
                    self.assertIn(key, sent)
                    self.assertGreaterEqual(when, sent[key])
                    self.assertEqual(state, "exact")
            score = grade(
                samples=frames,
                start=start,
                end=end,
                eligible=kind not in ("fee", "revoke"),
                max_gap=100,
            )
            score["confirmed"] = (
                score["outcome"] == "hit" and score["coverage"] and not score["flags"]
            )
            self.assertEqual(screen["score"], score)

    def test_archived_series(self):
        data = json.loads(REPORT.read_bytes())
        self.assertEqual(data["orders"], 0)
        self.assertEqual(data["versions"]["woocommerce"], data["versions"]["db_schema"])
        ids = data["ids"]
        self.assertEqual(ids, sorted(set(ids)))
        self.assertEqual(len(ids), 100)
        self.assertTrue(all(type(n) is int and n > 0 for n in ids))
        expected = [["live", s] for s in SLOTS] + [
            ["fee", 2],
            ["revoke", 2],
            ["late", 3],
            ["blackout", 3],
        ]
        self.assertEqual([t["spec"] for t in data["series"]], expected)
        sizes = {}
        previous = 0
        for t in data["series"]:
            with self.subTest(spec=t["spec"]):
                self.assertGreaterEqual(t["initial"][0], previous)
                self.check_trial(t, ids, sizes)
                previous = t["base"] + 5 * STEP

    def test_reject_altered_observations(self):
        data = json.loads(REPORT.read_bytes())
        first = data["series"][0]
        start = first["base"]
        for path, value in (
            (("offset",), 54),
            (("rounds", 2, "change", 2), 99999),
            (("rounds", 1, "source", "observed"), 0),
            (("rounds", 3, "source", "until"), 0),
            (("rounds", 2, "source", "amount"), 150000),
            (("rounds", 2, "edition"), 1),
            (("rounds", 1, "scans", "stable", "http", 0, 0), 200),
            (("rounds", 1, "scans", "grid", "http", 0, 1), 68),
            (("rounds", 1, "scans", "grid_data", "http", 0, 2), 270),
            (("rounds", 1, "scans", "api", "http", 0, 3), 1),
            (("rounds", 2, "scans", "unlimited", "http", 99, 0), 304),
            (("rounds", 2, "scans", "clock", "http", 0, 3), 500),
            (("rounds", 2, "scans", "item", "candidates"), ["UTC"]),
            (("rounds", 2, "scans", "stable", "got"), 0),
            (("rounds", 2, "scans", "stable", "from"), start + 4800),
            (("rounds", 2, "ref", 0, "total"), 140000),
            (("rounds", 2, "carts", "grid", 0, "sku"), "OW-098"),
            (("rounds", 2, "carts", "api", 1, 0), start),
            (("rounds", 2, "decisions", "clock", 0), "ineligible"),
            (("rounds", 2, "sent", "stable"), start),
            (("rounds", 3, "wanted"), {"api": "UTC"}),
            (("receipts", "grid"), [["UTC", 90000], ["UTC", 90000]]),
            (("screens", "item", "requested_ms"), 5500),
            (("screens", "grid", "score", "confirmed"), None),
        ):
            edited = deepcopy(first)
            target = edited
            for field in path[:-1]:
                target = target[field]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(AssertionError):
                self.check_trial(edited, data["ids"])

    def test_unreadable_sample_is_not_a_miss(self):
        # Perturb a no-send control. A missing display under incomplete
        # observation must be scored as unknown even if all other frames are blank.
        data = json.loads(REPORT.read_bytes())
        trial = data["series"][0]
        screen = trial["screens"]["item"]
        self.assertIsNone(screen["requested_ms"])
        raw = screen["samples"]
        raw["states"] = [[0, "unknown"], [1, "blank"]]
        result = grade(
            samples=decode(raw),
            start=trial["rounds"][2]["change"][1] - trial["base"],
            end=trial["rounds"][4]["change"][0] - trial["base"],
            eligible=True,
            max_gap=100,
        )
        self.assertEqual(result["outcome"], "unknown")
        self.assertFalse(result["coverage"])
        screen["score"] = dict(result, confirmed=False)
        self.check_trial(trial, data["ids"])
        screen["score"]["outcome"] = "miss"
        with self.assertRaises(AssertionError):
            self.check_trial(trial, data["ids"])

    def test_fee_revocation_and_late_publication_controls(self):
        data = json.loads(REPORT.read_bytes())
        fee, revoke, late, blackout = data["series"][-4:]
        self.assertEqual(len(fee["rounds"][2]["carts"]), 8)
        repeated = fee["rounds"][3]["decisions"]
        self.assertEqual(len(repeated), 6)
        self.assertTrue(all(state == "duplicate" for state, _ in repeated.values()))
        self.assertFalse(any(r["carts"] for r in revoke["rounds"]))
        for t, i in ((late, 2), (blackout, 2), (blackout, 3)):
            row = t["rounds"][i]
            self.assertEqual(row["ref"][0]["total"], 90000)
            self.assertTrue(all(s["got"] == 0 for s in row["scans"].values()))
            self.assertFalse(row["wanted"])
            self.assertEqual(row["scans"]["clock"]["http"][0][0], 304)
        for t in (fee, revoke, blackout):
            self.assertFalse(any(t["receipts"].values()))
        self.assertEqual(set(late["rounds"][3]["sent"]), set(KEYS))
        edited = deepcopy(revoke)
        edited["rounds"][2]["wanted"]["api"] = "UTC"
        with self.assertRaises(AssertionError):
            self.check_trial(edited, data["ids"])
        edited = deepcopy(blackout)
        edited["rounds"][3]["edition"] = 3
        with self.assertRaises(AssertionError):
            self.check_trial(edited, data["ids"])

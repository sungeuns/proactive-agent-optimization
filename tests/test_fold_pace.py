"""Replay paced publications, first handoff losses and actual visible spans offline."""

import json
import unittest
from hashlib import sha256

from tests.test_fold import NORMAL, ROOT, SKUS, compact, quote, table, traffic

WINDOW = {"paced": 1500, "long": 2000, "slow": 1200, "lost": 1200}
FEEDS = ["hb", "jb", "pb", "xb"]
REPORTS = ["js", "j3", "j5", "jb"]
MATCHES = quote(3000)
DISPLAY = {sku: f"{int(total):,}원" for sku, _, total in MATCHES}


def plain(start, end):
    lines = [
        f"meter-1 shop KR KRW winter from 0 step 1 at {start} before {end} depth 2",
        "SKU Unit Delivered",
        *(" ".join(row) for row in MATCHES),
    ]
    return "<pre>" + "<br>".join(lines) + "</pre>"


def chunk_cost(body):
    return len(f"{len(body):x}\r\n{body}\r\n".encode("ascii"))


def score(screen):
    spans = [last - first for _, _, first, last, _ in screen["runs"]]
    return tuple(sum(ms >= minimum for ms in spans) for minimum in (0, 200, 500))


class FoldPace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = (ROOT / "results/measured/fold-pace.json").read_bytes()
        cls.data = json.loads(raw)
        cls.digest = sha256(raw).hexdigest()

    def cases(self):
        for i, store in enumerate(self.data["stores"]):
            for name, sale in store["cases"].items():
                yield i, name, sale

    def test_store_deadline_and_equal_inputs(self):
        self.assertEqual(
            self.digest,
            "f894326da74693d38e43832eabdcb4a26a1fb6827a1d16df4ff7e8c4eab6fdb5",
        )
        plan = (ROOT / "research/fold-pace-plan.ko.md").read_bytes()
        self.assertEqual(self.data["plan"], sha256(plan).hexdigest())
        first, second = self.data["stores"]
        self.assertEqual(first["versions"], second["versions"])
        self.assertEqual(first["chromium"], second["chromium"])
        self.assertEqual(first["versions"]["woocommerce"], "11.4.1")
        for i, store in enumerate((first, second)):
            self.assertIs(store["reverse"], bool(i))
            self.assertEqual(store["orders"], 0)
            self.assertEqual(
                list(store["cases"]), list(WINDOW)[::-1] if i else list(WINDOW)
            )
        previous = 0
        for i, name, c in self.cases():
            start, end = c["start"], c["end"]
            self.assertTrue(previous < c["registered"] < c["ready"] < start - 350)
            self.assertEqual(end, (c["registered"] // 1000 + 7) * 1000)
            self.assertEqual(end - start, WINDOW[name])
            self.assertEqual(c["begun"], {"until": end, "count": 25})
            self.assertEqual(c["finished"], c["begun"])
            self.assertGreaterEqual(c["late"], end + 120)
            previous = c["late"]
            self.assertEqual(
                (c["before"], c["live"], c["after"]), (NORMAL, MATCHES, NORMAL)
            )
            payload = [
                "meter-1",
                ["shop", "KR", "KRW", "winter"],
                0,
                1,
                start,
                end,
                2,
                MATCHES,
            ]
            self.assertEqual(c["packet"], compact(payload))
            self.assertEqual(c["table"], table(start, end))
            paths = REPORTS
            if name in ("paced", "long"):
                self.assertEqual(c["plain"], plain(start, end))
                paths = FEEDS
            else:
                self.assertNotIn("plain", c)
            self.assertEqual(
                [p["id"] for p in c["results"]], paths[::-1] if i else paths
            )
            self.assertEqual(list(c["carts"]), paths[::-1] if i else paths)

    def test_complete_event_precedes_all_cart_work(self):
        for _, name, c in self.cases():
            for r in c["results"]:
                tag = r["id"]
                key = {"hb": "table", "pb": "plain"}.get(tag, "packet")
                self.assertEqual(r["publication"], "json" if key == "packet" else key)
                self.assertIs(r["fold"], tag != "js")
                body = c[key]
                self.assertEqual(r["bytes"], len(body.encode("ascii")))
                expected, invoice = traffic(body, MATCHES)
                self.assertEqual(r["lag"], 0)
                previous = r["sent"]
                self.assertGreaterEqual(previous, 0)
                if name in ("paced", "long"):
                    padding = 58 if tag == "xb" else 0
                    self.assertEqual(r["stream"]["extra"], padding)
                    event = f"data: {body}\n\n"
                    full = ": keepalive\n\n" * padding + event
                    self.assertEqual(
                        len(full), {"hb": 1430, "jb": 679, "pb": 597, "xb": 1433}[tag]
                    )
                    expected -= chunk_cost(event)
                    log = r["stream"]["log"]
                    for (at, n), begin in zip(
                        log, range(0, len(full), 64), strict=True
                    ):
                        chunk = full[begin : begin + 64]
                        self.assertEqual(n, len(chunk))
                        self.assertGreater(at, previous)
                        target = (3 * (begin + n) + 4) // 5
                        self.assertTrue(target <= at <= target + 2)
                        previous = at
                        expected += chunk_cost(chunk)
                else:
                    self.assertNotIn("stream", r)
                self.assertEqual(r["publicHttp"], expected)
                self.assertEqual(r["wire"], [invoice])
                (check,) = r["checks"]
                self.assertEqual(check["items"], SKUS)
                t, closed = r["saves"][0]
                self.assertEqual(closed, 0)
                requested, finished, cart = c["carts"][tag]
                self.assertTrue(previous <= t <= check["at"] < WINDOW[name] - 50)
                if "stream" in r:
                    self.assertLessEqual(check["at"] - previous, 3)
                self.assertTrue(
                    c["start"] + check["at"] <= requested < finished < c["end"]
                )
                self.assertEqual(cart, MATCHES)

    def test_handoff_size_commit_order_and_first_silent_loss(self):
        for _, name, c in self.cases():
            for r in c["results"]:
                tag = r["id"]
                size = {"js": 1, "j3": 3, "j5": 5}.get(tag, 25)
                self.assertEqual(len(r["saves"]), 1 + len(r["calls"]))
                previous = c["carts"][tag][1] - c["start"]
                lost = size if name == "lost" else 0
                self.assertEqual(r.get("discarded", 0), lost)
                ready = {}
                for k, (call, (saved, closed)) in enumerate(
                    zip(r["calls"], r["saves"][1:], strict=True)
                ):
                    self.assertEqual(call["items"], SKUS[k * size : (k + 1) * size])
                    self.assertEqual(closed, min(25, (k + 1) * size))
                    self.assertTrue(previous <= saved <= call["at"] < WINDOW[name])
                    if "ready" not in call:
                        self.assertIs(call, r["calls"][-1])
                        self.assertGreater(k, 0)
                        continue
                    delay = call["ready"] - call["at"]
                    self.assertGreaterEqual(
                        delay, 49 if name in ("slow", "lost") else 0
                    )
                    previous = call["ready"]
                    self.assertLess(previous, WINDOW[name])
                    if lost and k == 0:
                        continue
                    ready.update(dict.fromkeys(call["items"], previous))
                screen = r["screen"]
                writes = screen["writes"]
                self.assertEqual(
                    [sku for sku, _, _ in writes], SKUS[lost : lost + len(writes)]
                )
                for sku, price, at in writes:
                    self.assertEqual(price, DISPLAY[sku])
                    self.assertTrue(ready[sku] <= at < screen["cleared"])

    def test_each_visible_interval_agrees_with_cart_and_disappears(self):
        for _, name, c in self.cases():
            for r in c["results"]:
                s = r["screen"]
                limit = WINDOW[name]
                self.assertEqual((s["remaining"], s["late"]), (0, 0))
                self.assertTrue(0 <= s["first"] <= s["maxGap"] <= 35)
                self.assertTrue(limit + 120 <= s["last"] <= s["frames"] * s["maxGap"])
                self.assertTrue(limit - 60 <= s["cleared"] < limit)
                stamps = {sku: at for sku, _, at in s["writes"]}
                seen = set()
                for sku, price, first, last, frames in s["runs"]:
                    self.assertEqual(price, DISPLAY[sku])
                    self.assertNotIn(sku, seen)
                    self.assertTrue(stamps[sku] <= first <= last <= s["cleared"])
                    self.assertLessEqual(first - stamps[sku], s["maxGap"] + 1)
                    self.assertLessEqual(s["cleared"] - last, s["maxGap"] + 1)
                    self.assertTrue(1 <= frames <= s["frames"])
                    self.assertLessEqual(last - first, (frames - 1) * s["maxGap"])
                    seen.add(sku)
                for sku in set(stamps) - seen:
                    self.assertLessEqual(s["cleared"] - stamps[sku], s["maxGap"] + 1)

    def test_same_duration_for_each_cell_within_a_single_full_handoff(self):
        # The individual cells in these four simultaneous price boards
        # duplicate each other's timing. Do not treat them as independent.
        spans = {
            "paced": {
                "hb": [47, 50],
                "jb": [474, 550],
                "pb": [530, 550],
                "xb": [43, 50],
            },
            "long": {
                "hb": [601, 500],
                "jb": [1051, 983],
                "pb": [1084, 1050],
                "xb": [601, 500],
            },
        }
        for i, name, c in self.cases():
            if name not in spans:
                continue
            for r in c["results"]:
                s = r["screen"]
                self.assertEqual(len(r["calls"]), 1)
                self.assertEqual(len(s["runs"]), 25)
                duration = spans[name][r["id"]][i]
                self.assertEqual({b - a for _, _, a, b, _ in s["runs"]}, {duration})
                self.assertEqual(
                    score(s), (25, 25 * (duration >= 200), 25 * (duration >= 500))
                )

    def test_threshold_changes_which_report_size_has_the_best_minimum(self):
        # Per store, in REPORTS order: one frame, 200 ms and 500 ms.
        expected = {
            "slow": [
                [(10, 6, 1), (25, 18, 3), (25, 25, 5), (25, 25, 25)],
                [(9, 5, 0), (25, 18, 0), (25, 25, 0), (25, 25, 0)],
            ],
            "lost": [
                [(9, 5, 0), (22, 15, 0), (20, 20, 0), (0, 0, 0)],
                [(9, 5, 0), (22, 15, 0), (20, 20, 0), (0, 0, 0)],
            ],
        }
        controls = []
        for i, name, c in self.cases():
            if name not in expected:
                continue
            scores = {r["id"]: score(r["screen"]) for r in c["results"]}
            self.assertEqual([scores[k] for k in REPORTS], expected[name][i])
            controls.append(scores)
        self.assertEqual(len(controls), 4)
        for threshold, expected_minimum in enumerate(
            ([9, 22, 20, 0], [5, 15, 20, 0], [0, 0, 0, 0])
        ):
            self.assertEqual(
                [min(control[k][threshold] for control in controls) for k in REPORTS],
                expected_minimum,
            )

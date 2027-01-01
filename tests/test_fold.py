"""Independent checks on the timed WooCommerce and Chromium observations."""

import json
import unittest
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES = {
    "room": 2000,
    "short": 1000,
    "host": 1200,
    "equal": 1500,
    "narrow": 1500,
    "zip": 1500,
    "changed": 2000,
}
ORDER = ["hs", "jb", "hb", "js"]
# Pinned independently with Node 24 gzip. Other deflaters can differ by a few
# bytes; feed times below must use the compressor that ran the experiment.
GZIP = {
    "table": [[273] * 7, [274, 272, 273, 273, 274, 273, 273]],
    "json": [[181, 181, 182, 183, 182, 182, 180], [180, 181, 183, 183, 183, 183, 181]],
}
SKUS = [p + str(i) for p, n in [("A", 5), ("B", 5), ("C", 15)] for i in range(n)]
UNITS = dict(zip(SKUS, [97000, 96000, 95000, 97000, 98000] * 5, strict=True))
NORMAL = [[s, "110000", "110000"] for s in SKUS]


def quote(fee):
    return [[s, str(n), str(n + fee)] for s, n in UNITS.items()]


def compact(data):
    return json.dumps(data, separators=(",", ":"))


def table(start, end):
    rows = "".join(
        f"<tr><td>{sku}</td><td>{unit}</td><td>{unit + 3000}</td></tr>"
        for sku, unit in UNITS.items()
    )
    return (
        "<table><caption>meter-1 shop KR KRW winter from 0 step 1 "
        f"at {start} before {end} depth 2</caption>"
        "<thead><tr><th>SKU</th><th>Unit</th><th>Delivered</th></tr></thead>"
        f"<tbody>{rows}</tbody></table>"
    )


def traffic(publication, rows):
    # Reconstruct both HTTP/1.1 exchanges with equal-width transient values.
    def head(*lines):
        return "\r\n".join(lines) + "\r\n\r\n"

    def chunk(text):
        return f"{len(text):x}\r\n{text}\r\n"

    stamp = "Date: Sun, 27 Dec 2026 07:00:00 GMT"
    keep = ("Connection: keep-alive", "Keep-Alive: timeout=5")
    request = head(
        "GET /offers HTTP/1.1",
        "host: 127.0.0.1:45678",
        "connection: keep-alive",
        "Accept: text/event-stream",
        "Accept-Encoding: identity",
        "accept-language: *",
        "sec-fetch-mode: cors",
        "user-agent: node",
        "pragma: no-cache",
        "cache-control: no-cache",
    )
    response = (
        head(
            "HTTP/1.1 200 OK",
            "Cache-Control: no-store, no-transform",
            "Content-Security-Policy: default-src 'none'; script-src 'self'; "
            "style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; "
            "base-uri 'none'; form-action 'none'",
            "Referrer-Policy: no-referrer",
            "X-Content-Type-Options: nosniff",
            "Content-Type: text/event-stream; charset=utf-8",
            "X-Accel-Buffering: no",
            stamp,
            *keep,
            "Transfer-Encoding: chunked",
        )
        + chunk("retry: 1000\n: open\n\n")
        + chunk(f"data: {publication}\n\n")
    )
    body = compact(["cart-1", "x" * 22, SKUS])
    received = compact(["cart-1", "x" * 22, 1800000000000, rows])
    post = (
        head(
            "POST /checks HTTP/1.1",
            "Content-Type: application/json",
            f"Content-Length: {len(body)}",
            "Host: 127.0.0.1:45678",
            keep[0],
        )
        + body
    )
    reply = (
        head(
            "HTTP/1.1 200 OK",
            "Content-Type: application/json",
            f"Content-Length: {len(received)}",
            "Cache-Control: private, no-store",
            stamp,
            *keep,
        )
        + received
    )
    return len(request + response), {
        "request": len(post),
        "response": len(reply),
        "sent": len(body),
        "received": len(received),
        "count": 25,
        "reuse": False,
    }


def qualifies(first, last, frames, duration):
    return 0 <= first <= last < duration and frames > 1 and last - first >= 200


class Fold(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = (ROOT / "results/measured/fold.json").read_bytes()
        cls.digest = sha256(raw).hexdigest()
        cls.data = json.loads(raw)

    def trials(self):
        for i, store in enumerate(self.data["stores"]):
            for name, c in store["cases"].items():
                for path in c["results"]:
                    yield i, name, c, path

    def test_plan_order_and_actual_store_deadlines(self):
        self.assertEqual(
            self.digest,
            "8639b0a111b8a63dede446cd1193835b8c0adb59c4ec16b89823208c92ce92ba",
        )
        plan = (ROOT / "research/fold-plan.ko.md").read_bytes()
        self.assertEqual(self.data["plan"], sha256(plan).hexdigest())
        first, second = self.data["stores"]
        self.assertEqual(first["versions"], second["versions"])
        self.assertEqual(first["chromium"], second["chromium"])
        self.assertEqual(first["versions"]["wordpress"], "7.2")
        self.assertEqual(first["versions"]["woocommerce"], "11.4.1")
        self.assertEqual(first["versions"]["timezone"], "Asia/Seoul")
        previous = 0
        for i, store in enumerate((first, second)):
            self.assertIs(store["reverse"], bool(i))
            self.assertEqual(store["orders"], 0)
            self.assertEqual(
                list(store["cases"]), list(CASES)[::-1] if i else list(CASES)
            )
            for name, c in store["cases"].items():
                start, end = c["start"], c["end"]
                order = ORDER[::-1] if i else ORDER
                self.assertEqual([r["id"] for r in c["results"]], order)
                self.assertEqual(list(c["carts"]), order)
                self.assertEqual(end, (c["registered"] // 1000 + 7) * 1000)
                self.assertEqual(end - start, CASES[name])
                self.assertTrue(previous < c["registered"] < c["ready"] < start - 350)
                self.assertEqual(c["begun"], {"until": end, "count": 25})
                self.assertEqual(c["finished"], c["begun"])
                self.assertGreaterEqual(c["late"], end + 120)
                previous = c["late"]
                self.assertEqual(c["before"], NORMAL)
                self.assertEqual(c["after"], NORMAL)
                self.assertEqual(c["live"], quote(6000 if name == "changed" else 3000))
                for requested, ended, rows in c["carts"].values():
                    self.assertTrue(start <= requested < ended < end)
                    self.assertEqual(rows, c["live"])

    def test_paired_templates_include_every_item_price_total_and_expiry(self):
        for store in self.data["stores"]:
            for c in store["cases"].values():
                start, end = c["start"], c["end"]
                payload = [
                    "meter-1",
                    ["shop", "KR", "KRW", "winter"],
                    0,
                    1,
                    start,
                    end,
                    2,
                    quote(3000),
                ]
                self.assertEqual(c["packet"], compact(payload))
                self.assertEqual(c["table"], table(start, end))
                for r in c["results"]:
                    self.assertIs(r["fold"], r["id"][1] == "b")
                    self.assertEqual(
                        r["publication"], "table" if r["id"][0] == "h" else "json"
                    )

    def test_public_and_cart_bytes_and_delay_models(self):
        for i, name, c, r in self.trials():
            body = c["table"] if r["publication"] == "table" else c["packet"]
            self.assertEqual(r["bytes"], len(body.encode("ascii")))
            self.assertEqual(
                r["gzip"], GZIP[r["publication"]][i][list(CASES).index(name)]
            )
            lag = {
                "equal": 600,
                "narrow": (3 * len(body) + 4) // 5,
                "zip": (3 * r["gzip"] + 4) // 5,
            }.get(name, 0)
            self.assertEqual(r["lag"], lag)
            self.assertTrue(lag <= r["sent"] < CASES[name])
            public, full = traffic(body, c["live"])
            self.assertEqual(r["publicHttp"], public)
            self.assertEqual(r["wire"], [full])

    def test_report_order_and_committed_state_before_each_handoff(self):
        for _, name, c, r in self.trials():
            (check,) = r["checks"]
            self.assertEqual(check["items"], SKUS)
            saves = r["saves"]
            self.assertEqual(saves[0][1], 0)
            requested, ended, _ = c["carts"][r["id"]]
            self.assertTrue(
                r["sent"] <= saves[0][0] <= check["at"] <= requested - c["start"]
            )
            self.assertLess(check["at"], CASES[name] - 50)
            self.assertEqual(len(saves), len(r["calls"]) + 1)
            cursor = ended - c["start"]
            count = 0
            for call, (saved, closed) in zip(r["calls"], saves[1:], strict=True):
                self.assertTrue(cursor <= saved <= call["at"] < CASES[name])
                self.assertEqual(call["items"], SKUS if r["fold"] else [SKUS[count]])
                count += len(call["items"])
                self.assertEqual(closed, count)
                if "ready" not in call:
                    self.assertEqual(name, "host")
                    self.assertIs(call, r["calls"][-1])
                    continue
                cursor = call["ready"]
                self.assertTrue(call["at"] <= cursor < CASES[name])
                if name == "host":
                    self.assertGreaterEqual(cursor - call["at"], 49)

    def test_changed_fee_suppresses_stale_prices_even_when_still_affordable(self):
        for store in self.data["stores"]:
            c = store["cases"]["changed"]
            allowed = [
                s for s, p, t in c["live"] if int(p) <= 98000 and int(t) <= 101000
            ]
            self.assertEqual(allowed, ["A2", "B2", "C2", "C7", "C12"])
            for r in c["results"]:
                self.assertNotIn("cancelled", r["wire"][0])
                self.assertEqual(r["calls"], [])
                self.assertEqual(r["screen"]["writes"], [])
                self.assertEqual(r["screen"]["runs"], [])

    def test_continuous_visible_frames_and_expiry(self):
        for _, name, c, r in self.trials():
            s = r["screen"]
            limit = CASES[name]
            self.assertTrue(0 <= s["first"] <= s["maxGap"] <= 31)
            self.assertGreaterEqual(s["last"], limit + 120)
            self.assertLessEqual(s["last"], s["frames"] * s["maxGap"])
            self.assertTrue(limit - 60 <= s["cleared"] < limit)
            self.assertEqual((s["late"], s["remaining"]), (0, 0))
            ready = {
                sku: call["ready"]
                for call in r["calls"]
                if "ready" in call
                for sku in call["items"]
            }
            totals = {sku: f"{int(t):,}원" for sku, _, t in c["live"]}
            writes = s["writes"]
            self.assertEqual([x[0] for x in writes], list(ready)[: len(writes)])
            stamped = {}
            for sku, value, at in writes:
                self.assertNotIn(sku, stamped)
                self.assertEqual(value, totals[sku])
                self.assertTrue(ready[sku] <= at < s["cleared"])
                stamped[sku] = at
            seen = set()
            for sku, value, first, last, frames in s["runs"]:
                self.assertNotIn(sku, seen)
                seen.add(sku)
                self.assertEqual(value, totals[sku])
                self.assertTrue(stamped[sku] <= first <= last <= s["cleared"])
                self.assertTrue(1 <= frames <= s["frames"])
                self.assertLessEqual(last - first, (frames - 1) * s["maxGap"])
                self.assertLessEqual(first - stamped[sku], s["maxGap"] + 1)
                self.assertLessEqual(s["cleared"] - last, s["maxGap"] + 1)
            for sku in set(stamped) - seen:
                self.assertLessEqual(s["cleared"] - stamped[sku], s["maxGap"] + 1)

    def test_counts_from_frames_not_dom_changes_or_handoffs(self):
        # Expected individual SKU successes, per shop and path. The same
        # discount was replayed by four agents, not four independent sales.
        all_hits = [25, 25, 25, 25]
        counts = {
            "room": [all_hits, all_hits],
            "short": [all_hits, [25, 0, 25, 8]],
            "host": [[6, 25, 25, 6], [5, 25, 25, 5]],
            "equal": [[25, 25, 25, 3], all_hits],
            "narrow": [[0, 25, 0, 25], [0, 25, 0, 25]],
            "zip": [all_hits, all_hits],
            "changed": [[0] * 4, [0] * 4],
        }
        for i, name, c, r in self.trials():
            with self.subTest(store=i, case=name, path=r["id"]):
                runs = r["screen"]["runs"]
                eligible = {
                    sku: f"{int(t):,}원"
                    for sku, u, t in c["live"]
                    if int(u) <= 98000 and int(t) <= 101000
                }
                self.assertEqual(len(eligible), 5 if name == "changed" else 25)
                hits = {
                    sku
                    for sku, value, first, last, frames in runs
                    if eligible.get(sku) == value
                    and qualifies(first, last, frames, CASES[name])
                }
                count = counts[name][i][ORDER.index(r["id"])]
                self.assertEqual(hits, set(SKUS[:count]))
                if name == "narrow":
                    self.assertEqual(len(runs), 25)
                    for _, _, first, last, _ in runs:
                        if r["publication"] == "table":
                            self.assertLessEqual(last - first, 83)
                        else:
                            self.assertGreaterEqual(last - first, 450)
                if name == "host" and not r["fold"]:
                    self.assertEqual(len(r["calls"]), 12)
                    self.assertEqual(sum("ready" in x for x in r["calls"]), 11)
                    self.assertEqual(len(r["screen"]["writes"]), 9 + i)
                    self.assertEqual(len(runs), 9)
                if (name, i, r["id"]) in (("short", 1, "js"), ("equal", 0, "js")):
                    self.assertEqual(
                        max(last - first for _, _, first, last, _ in runs), 200
                    )

    def test_score_boundaries(self):
        self.assertFalse(qualifies(600, 799, 13, 1000))
        self.assertTrue(qualifies(600, 800, 13, 1000))
        self.assertFalse(qualifies(800, 1000, 13, 1000))
        self.assertFalse(qualifies(600, 800, 1, 1000))

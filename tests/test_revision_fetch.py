"""Rebuild request paths and regrade every observed cleartext notice offline."""

import hashlib
import json
import unittest
from copy import deepcopy

from optional import revision_fetch as study

ACCEPT = "text/markdown, text/html;q=0.9, */*;q=0.1"


class RevisionFetch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(study.REPORT.read_bytes())
        cls.rows = {(r["format"], r["lane"]): r for r in cls.data["rows"]}

    def test_panel(self):
        self.assertEqual(self.data["openclaw"], "2026.12.12")
        self.assertEqual(
            self.data["reader_sha256"],
            "648955e062b511cadbc01640f713218edfa70bd535e9b0926349ad0f830de4a5",
        )
        self.assertEqual(self.data["steps"], [list(t) for t in study.STEPS])
        self.assertEqual(len(self.data["rows"]), 32)
        self.assertEqual(
            set(self.rows), {(f, k) for f in study.FORMATS for k in study.LANES}
        )
        samples = [s for r in self.rows.values() for s in r["samples"]]
        self.assertEqual(len(samples), 768)
        self.assertEqual(
            sum(s["source"] in {"default", "disabled"} for s in samples), 648
        )
        self.assertEqual(sum(len(s["calls"]) for s in samples), 440)

    def replay(self, r):
        lane, fmt = r["lane"], r["format"]
        home = f"/{fmt}/{lane}/Q"
        bodies = study.expected_bytes(fmt)
        seen = {}
        last_signal = high = 0
        held = None
        tag = None

        def expect(req, method, path, n, prior=None):
            body = bodies[n - 1]
            token = f'"{n}-{hashlib.sha256(body).hexdigest()}"'
            status = 304 if token == prior else 200
            omit_tag = lane in ("default", "no_store")
            if omit_tag:
                cc = "no-store" if lane == "no_store" else None
            elif path == home:
                cc = "no-cache, max-age=0, must-revalidate"
            else:
                cc = "public, max-age=86400, immutable"
            self.assertEqual(
                req,
                {
                    "method": method,
                    "path": path,
                    "number": n,
                    "tag": None if omit_tag else token,
                    "status": status,
                    "prior": prior,
                    "control": cc,
                    "accept": ACCEPT,
                    "bytes": len(body) if status == 200 and method == "GET" else 0,
                },
            )
            return token

        for i, ((n, sig), sample) in enumerate(
            zip(study.STEPS, r["samples"], strict=True)
        ):
            calls = sample["calls"].copy()
            if lane == "conditional":
                self.assertEqual(len(calls), 1)
                tag = expect(calls.pop(), "GET", home, n, tag)
                self.assertEqual(sample["source"], "conditional")
                self.assertEqual(sample["path"], home)
                self.assertEqual(
                    sample["sha256"], hashlib.sha256(bodies[n - 1]).hexdigest()
                )
                continue
            if sig is not None:
                last_signal = sig
                high = max(high, sig)
            if lane == "head" or (lane == "periodic" and i % 4 == 0):
                tag = expect(calls.pop(0), "HEAD", home, n, tag)
                high = n
            path = home
            number = n
            if lane in ("path", "query", "ordered", "periodic", "head"):
                number = last_signal if lane in ("path", "query") else high
                path += ("?v=" if lane == "query" else "/v") + str(number)
            self.assertEqual(sample["path"], path)
            self.assertEqual(
                sample["extractor"], "readability" if fmt == "html" else "cf-markdown"
            )
            self.assertIs(sample["truncated"], False)
            keep = lane.startswith("keep")
            phase = ["keep_a", "keep_b", "keep_c", "keep_d"][i % 4]
            if keep and sig is None and lane != phase:
                self.assertEqual(calls, [])
                self.assertEqual(sample["source"], "held")
                self.assertEqual(study.received(sample, fmt), held)
                continue
            bypass = lane == "disabled" or (
                i > 0 and (keep or (lane == "on_signal" and sig is not None))
            )
            self.assertEqual(sample["source"], "disabled" if bypass else "default")
            cached = not bypass and path in seen
            self.assertIs(sample["cached"], cached)
            self.assertEqual(len(calls), int(not cached))
            if not cached:
                expect(calls[0], "GET", path, number)
                if not bypass:
                    seen[path] = number
            held = study.TIMES[(seen[path] if cached else number) - 1]
            self.assertEqual(study.received(sample, fmt), held)

    def test_reconstruct_every_step(self):
        for key, r in self.rows.items():
            with self.subTest(key=key):
                self.replay(r)
                self.assertEqual(study.summarize(r), r["summary"])

    def test_panel_counts_and_backslides(self):
        for fmt in study.FORMATS:
            row = {lane: self.rows[fmt, lane]["summary"] for lane in study.LANES}
            self.assertEqual(
                [s["correct"] for s in row.values()],
                [2, 2, 2, 24, 16, 13, 13, 18, 19, 24, 24, 20, 21, 23, 21, 20],
            )
            self.assertEqual(row["on_signal"]["regressions"], [4, 12, 17, 24])
            self.assertEqual(row["keep"]["regressions"], [])
            self.assertEqual(row["keep"]["get"], row["on_signal"]["get"])
            self.assertEqual(row["path"], row["query"])
            self.assertEqual(row["ordered"]["ignored_cancel"], 2)
            self.assertEqual(row["head"]["unchanged"], 16)
            self.assertEqual(row["head"]["bytes"], row["conditional"]["bytes"])
            self.assertEqual(
                row["head"]["bytes"], sum(map(len, study.expected_bytes(fmt)))
            )

    def test_tampering(self):
        for lane, index, key, value in (
            ("keep", 1, "text", "Q 할인 일정 취소"),
            ("ordered", 2, "truncated", True),
            ("disabled", 0, "cached", True),
            ("path", 2, "path", "/Q/v1"),
            ("conditional", 1, "sha256", "0" * 64),
        ):
            r = deepcopy(self.rows["html", lane])
            r["samples"][index][key] = value
            with self.assertRaises((ValueError, AssertionError)):
                self.replay(r)
        r = deepcopy(self.rows["html", "head"])
        r["samples"][1]["calls"][0]["prior"] = None
        with self.assertRaises(AssertionError):
            self.replay(r)

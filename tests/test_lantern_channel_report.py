"""Check held-out copy, request paths, guest authorization and observed displays."""

import io
import unittest
import zipfile
from contextlib import contextmanager
from statistics import median

from optional import lantern_channel as v
from tools import roster_kit


class PublicChannel(unittest.TestCase):
    @contextmanager
    def reject(self, key):
        doc = v.load(key)
        yield doc["rows"]
        with self.assertRaises((ValueError, RuntimeError)):
            v.check(key, doc)

    def test_all_groups(self):
        docs = {k: v.load(k) for k in v.PINS}
        self.assertEqual(len(docs), 14)
        self.assertEqual(sum(d["requests"] for d in docs.values()), 927)
        stats = {k: v.check(k, d) for k, d in docs.items()}
        for key in v.CLOCK:
            self.assertEqual(stats[key]["overlap"][0], 6)
            self.assertEqual(stats[key]["sale"][0], 0)
        self.assertEqual(
            [stats["stable-" + z]["gmtOverlap"] for z in v.ZONES],
            [[0, 0], [6, 1], [6, 100]],
        )

        def combine(group):
            return [
                sum(stats[group + "-" + suffix][k] for suffix in ("a", "b"))
                for k in stats[group + "-a"]
            ]

        self.assertEqual(combine("open"), [6, 15, 15, 15, 19])
        self.assertEqual(combine("short"), [2, 6, 0, 1, 7])
        self.assertEqual(combine("resume"), [10, 15])
        self.assertEqual(combine("retry"), [20])
        rows = [
            r
            for g in ("retry-a", "retry-b")
            for r in docs[g]["rows"]
            if r["delay"] != 2100
        ]
        self.assertEqual(sum(len(r["wakes"]) for r in rows), 30)
        self.assertEqual(sum(len(w["carts"]) for r in rows for w in r["wakes"]), 20)

    def test_timing_ratios(self):
        rows = [
            r
            for g in ("open-a", "open-b")
            for r in v.load(g)["rows"]
            if r["kind"] == "sale"
        ]

        def ratio(k):
            pairs = []
            for r in rows:
                a, b = (r["lanes"][x] for x in (k, "marker"))
                if min(a["ms"], b["ms"]) >= 500:
                    t = r["seller"]["saved"]
                    pairs.append((a["first"] - t) / (b["first"] - t))
            return len(pairs), round(median(pairs), 2)

        self.assertEqual(ratio("model"), (15, 2.61))
        self.assertEqual(ratio("rule"), (15, 1.01))

    def test_clock(self):
        with self.reject("utc") as rows:
            rows[0]["cut"] += 1
        with self.reject("stable-seoul") as rows:
            rows[1]["reads"]["local"]["product"] = rows[1]["reads"]["list"]["product"]
        with self.reject("stable-york") as rows:
            rows[-1]["reads"]["overlap"]["ids"].append(555)
        with self.reject("seoul") as rows:
            rows[0]["seller"]["local"] = rows[0]["seller"]["utc"]

    def test_queries(self):
        with self.reject("open-a") as rows:
            rows[1]["poll"][0]["path"] += "&include=10"
        with self.reject("open-b") as rows:
            rows[0]["contrast"]["item"]["short_description"] += "a"
        with self.reject("open-a") as rows:
            rows[0]["poll"][0]["rows"][0]["sku"] = "OTHER-22"
        with self.reject("open-b") as rows:
            rows[-2]["poll"] = rows[0]["poll"]

    def test_displays(self):
        with self.reject("short-a") as rows:
            rows[0]["lanes"]["marker"]["ms"] = 500
        with self.reject("open-a") as rows:
            rows[0]["lanes"]["rule"]["choice"] = "OTHER001"
        with self.reject("open-b") as rows:
            rows[5]["lanes"]["marker"]["send"] = rows[5]["start"]
        with self.reject("open-a") as rows:
            rows[0]["bills"][0]["total"] = 100000

    def test_resumed(self):
        with self.reject("retry-a") as rows:
            rows[0]["wakes"].pop()
        with self.reject("retry-b") as rows:
            rows[0]["wakes"][1]["reads"][0]["path"] += "&sku=TEA-1"
        with self.reject("retry-b") as rows:
            rows[1]["wakes"][0]["ready"]["krw"] = 100000
        with self.reject("resume-a") as rows:
            rows[0]["lanes"]["late"]["ms"] = 5000
        with self.reject("resume-a") as rows:
            rows[0]["later"] = False

    def test_packaged(self):
        with zipfile.ZipFile(io.BytesIO(roster_kit.package())) as z:
            for name in (
                "docs/coupon.ko.html",
                "pilot/lantern-channel.ko.md",
                "tools/lantern_channel_watch.py",
                "examples/lantern/channel.py",
                "examples/lantern/channel.json",
            ):
                self.assertEqual(
                    z.read(roster_kit.NAME + "/" + name), (v.ROOT / name).read_bytes()
                )


if __name__ == "__main__":
    unittest.main()

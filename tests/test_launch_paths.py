"""Frozen public path inventory and synthetic entry-page regressions, all offline."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import launch_paths as p


class EntryPoints(unittest.TestCase):
    def test_frozen_sources_and_order(self):
        baseline = p.baseline()
        self.assertTrue(baseline["matches_source"])
        stats = p.inventory(baseline)
        self.assertEqual(
            [stats[n]["references"] for n in p.ENTRIES], [62, 428, 455, 153]
        )
        self.assertEqual(stats[p.WEB]["in_details"], 39)
        self.assertEqual(stats[p.START]["plain_paths"], 153)
        self.assertEqual(
            sum(stats[n]["checks"].get("external", 0) for n in p.ENTRIES), 7
        )
        self.assertEqual(sum(stats[n]["checks"].get("script", 0) for n in p.ENTRIES), 2)
        self.assertFalse(any(v["issues"] for v in stats.values()))
        web = baseline["paths"]["old"]
        self.assertEqual(p.totals(web), {"items": 71, "actions": 6})
        self.assertEqual(web["agent"]["ranks"], [10, 5])
        self.assertEqual(web["merchant"]["open_details"], 1)
        self.assertEqual(baseline["paths"]["alternatives"]["watch"]["items"], 1)
        self.assertEqual(baseline["paths"]["alternatives"]["merchant_file"], None)
        for name, rank in (
            (p.EN, [290, 101, 40, 119]),
            (p.KO, [320, 114, 51, 134]),
            (p.START, [144, 52, 29, 64]),
        ):
            hits = baseline["paths"]["order"][name]["old"]
            self.assertEqual([hits[role][0] for role in p.OLD], rank)

    def test_edited_baseline_rejected(self):
        with patch.object(p, "PRIOR_SHA", "0" * 64), self.assertRaises(ValueError):
            p.baseline()

    def test_html_disclosures_and_literal_text(self):
        body = b"""<a href="one">one</a><details open><details>
        <a href="two">two</a></details></details>
        <script>const injected='<a href="skip">';</script>
        <a href="three">three</a>"""
        self.assertEqual(
            p.refs(p.WEB, body), [["one", 1, 0], ["two", 2, 1], ["three", 4, 0]]
        )
        text = b"""[go](docs/launch.ko.html#merchant) OfferWatch-Agenda.zip
        ~~~
        [go](docs/ignored.html)
        ~~~
        docs/pin.ko.html"""
        self.assertEqual(
            p.refs(p.START, text),
            [
                ["docs/launch.ko.html#merchant", 1, 0],
                ["OfferWatch-Agenda.zip", 1, -1],
                ["docs/pin.ko.html", 5, -1],
            ],
        )
        self.assertEqual(p.refs(p.KO, text), [["docs/launch.ko.html#merchant", 1, 0]])

    def test_link_resolution(self):
        read = {
            "a.html": b'<a id="shop"></a><b id="one"></b><p id="one"></p><script>if(location.hash==="#guard")show()</script>',
            "read.md": b"## 5. Agent guide",
        }.get
        for url, expected in (
            ("../a.html?x=2#shop", "id"),
            ("../a.html#one", "ambiguous"),
            ("../a.html#guard", "script"),
            ("../a.html#oops", "no_target"),
            ("../read.md#5-agent-guide", "heading"),
            ("missing", "missing"),
            ("../a.html", "local"),
            ("https://example.invalid", "external"),
            ("//example.invalid", "external"),
            ("../../x", "outside"),
        ):
            self.assertEqual(p.status(p.targets(p.WEB, url), read), expected)
        self.assertEqual(p.targets(p.WEB, "#watch"), p.WEB + "#watch")

    def test_direct_links_vs_one_common_hub(self):
        baseline = p.baseline()
        current = deepcopy(baseline)
        files = current["sources"]
        files[p.LAUNCH] = {
            "refs": [["#" + role, 1, 0] for role in p.OLD],
            "sha256": "a" * 64,
            "checks": {"id": 4},
            "errors": [],
        }
        for name in (p.EN, p.KO, p.START):
            files[name]["refs"].insert(0, [p.LAUNCH, 1, 0])
        files[p.WEB]["refs"] = [["launch.ko.html", 1, 0]]
        current["paths"] = p.summarize(files, True)
        common = p.compare(baseline, current)
        self.assertEqual(common["after"]["sum"], {"actions": 8, "items": 14})
        self.assertTrue(p.complete(common))
        files[p.WEB]["refs"] = [["launch.ko.html#" + k, 1, 0] for k in p.OLD]
        current["paths"] = p.summarize(files, True)
        direct = p.compare(baseline, current)
        self.assertEqual(direct["after"]["sum"], {"actions": 4, "items": 10})
        self.assertTrue(p.complete(direct))
        current["matches_source"] = False
        self.assertFalse(p.complete(p.compare(baseline, current)))
        current["matches_source"] = True
        files[p.LAUNCH]["errors"] = [[1, "no_target"]]
        self.assertFalse(p.complete(p.compare(baseline, current)))
        files[p.LAUNCH]["errors"] = []
        files[p.LAUNCH]["refs"].pop()
        self.assertFalse(p.complete(p.compare(baseline, current)))

    def test_no_route_is_not_zero(self):
        self.assertIsNone(p.trail({p.WEB: {}}, p.NEW["agent"]))
        self.assertIsNone(p.totals({"agent": None}))

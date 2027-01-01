"""Keep the published demo, downloadable ZIPs and observed outcomes aligned."""

import json
import re
import unittest

from optional import catch_renew_launch_kit as kit

PUBLIC = kit.ROOT / "docs"


def saved(name):
    return json.loads((kit.ROOT / f"results/catch-renew-{name}.json").read_bytes())


class Homepage(unittest.TestCase):
    def test_live_downloads(self):
        for name, payload in [
            (kit.OUT.name, kit.bundle()),
            (kit.SHOP, kit.seller()),
            ("guide.ko.md", (kit.ROOT / "pilot/renew-launch.ko.md").read_bytes()),
        ]:
            with self.subTest(asset=name):
                self.assertEqual((PUBLIC / "downloads" / name).read_bytes(), payload)
                self.assertIn(
                    f'href="downloads/{name}"', (PUBLIC / "index.html").read_text()
                )

    def test_replay_times_match_observed_frames(self):
        js = (PUBLIC / "home.js").read_text()
        sample = saved("launch")["main"]
        options = dict(re.findall(r"^\s+([a-z]+): (\[[0-9, ]+\]),$", js, re.MULTILINE))
        self.assertEqual(
            set(options), {"scheduled", "lower", "fee", "sold", "surprise", "withdraw"}
        )
        for case, line in options.items():
            total, *times = json.loads(line)
            self.assertEqual(times, sample[case]["json30"]["visible"])
            self.assertEqual(total, {"fee": 100001, "lower": 99000}.get(case, 100000))

    def test_charts_match_results(self):
        js = (PUBLIC / "home.js").read_text()
        flash = saved("flash")
        series = flash["pooled"]
        pairs = [
            (series[key]["shown"], series[key]["trials"])
            for key in ("fixed_html", "fixed_json", "wake_html", "wake_json")
        ]
        original = saved("launch")
        pairs += [
            (original["correct"][key], original["valid"])
            for key in ("fixed30", "html30", "json30")
        ]
        chart = re.findall(
            r"· (?:HTML|JSON)\x22,\s*(\d+),\s*(\d+),\s*(?:true|false)", js
        )
        self.assertEqual([(int(x), int(n)) for x, n in chart], pairs)
        self.assertEqual({p["gets"] for p in series.values()}, {36})
        self.assertEqual(sum(p["trials"] for p in flash["controls"].values()), 20)
        self.assertEqual(sum(p["shown"] for p in flash["controls"].values()), 0)
        self.assertEqual(original["controls"], 50)
        self.assertEqual(original["wrong"], 0)

    def test_subpath_and_links(self):
        intro = (PUBLIC / "index.html").read_text()
        self.assertIn("connect-src 'none'", intro)
        self.assertTrue((PUBLIC / ".nojekyll").is_file())
        self.assertNotRegex(intro, r'(?:href|src)="/')
        for link in re.findall(r'href="#([^"]+)"', intro):
            self.assertEqual(intro.count('id="' + link + '"'), 1)
        self.assertEqual(len(re.findall(r"<h1\b", intro)), 1)

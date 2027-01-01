"""Discovery tests with invented documents. All inputs are local."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.sub_sources import ATOM, OUT, headers, inspect, read, summarize

BASE = "https://vendor.invalid/news"
RSS = b"""<rss xmlns:atom="http://www.w3.org/2005/Atom"><channel>
<atom:link rel="self" href="/news"/><atom:link rel="hub" href="/notify?feed=1"/>
<item><atom:link rel="self" href="/story/1"/></item></channel></rss>"""


class SourceTests(unittest.TestCase):
    def test_redirect_metadata_and_unknown_response(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            meta = folder / "demo.meta"
            (folder / "demo.body").write_bytes(b"<head></head>")
            meta.write_text(
                "HTTP/2 301\nLink: </a>; rel=hub, </news>; rel=self\n"
                "HTTP/2 200\nContent-Type: text/html\nFinal: " + BASE + "\n"
            )
            r, _ = read(folder, "demo", BASE, False)
            self.assertFalse(r["strict"])
            self.assertFalse(r["has_link"])
            with self.assertRaises(ValueError):
                read(folder, "demo", BASE + "/other", False)
            meta.write_text(meta.read_text().replace("HTTP/2 200", "HTTP/2 503"))
            with self.assertRaises(ValueError):
                read(folder, "demo", BASE, False)

    def test_http_priority_with_quoted_delimiters(self):
        fields = ['</h?a=1,2>; title="comma, semi; here"; rel=hub, </news>; rel="self"']
        record, _ = inspect(BASE, b'<head><link href="/bad" rel=self></head>', fields)
        self.assertTrue(record["strict"])
        self.assertTrue(record["http"]["same_self"])
        self.assertEqual(record["http"]["hubs_with_query"], 1)
        self.assertFalse(record["embedded"]["pair"])

    def test_disjoint_relations_must_not_be_combined(self):
        body = b'<head><link rel="self" href="/news"></head><body><link rel="hub" href="/hub"></body>'
        record, _ = inspect(BASE, body, ['</h>;rel="hub"'])
        self.assertFalse(record["relevant"])
        self.assertFalse(record["strict"])
        self.assertEqual(record["embedded"]["hub"], 0)

    def test_ordinary_link_is_separate_from_alternate(self):
        body = b'<head><link rel=alternate type="application/rss+xml" href="/comments/feed/"></head><body><a href="/news/feed.xml">RSS</a></body>'
        record, candidates = inspect(BASE, body, [])
        self.assertEqual(candidates, [BASE + "/feed.xml"])
        self.assertEqual(record["alternates"], 0)
        self.assertFalse(record["strict"])

    def test_unrelated_header_and_entry_scope(self):
        record, _ = inspect(BASE, RSS, ['</api>;rel="canonical"'], True)
        self.assertFalse(record["strict"])
        self.assertTrue(record["relevant"])
        self.assertEqual(record["embedded"]["self"], 1)
        self.assertTrue(record["embedded"]["https_pair"])
        self.assertTrue(inspect(BASE, RSS, [], True)[0]["strict"])

    def test_atom_feed_namespace(self):
        atom = f'<feed xmlns="{ATOM[1:-1]}" xml:base="/f/"><link rel="self" href="../news"/><link rel="hub" href="hub"/><link rel="hub" href="hub2"/><entry><link rel="self" href="item"/></entry></feed>'.encode()
        record, _ = inspect(BASE, atom, [], True)
        self.assertEqual(record["type"], "atom")
        self.assertEqual(record["embedded"]["hub"], 2)
        self.assertTrue(record["embedded"]["same_self"])
        self.assertTrue(record["strict"])
        with self.assertRaises(ValueError):
            inspect(BASE, b"<!DOCTYPE rss>" + RSS, [], True)

    def test_duplicates_and_anchored_links(self):
        base = "<https://vendor.invalid/h>; rel=hub"
        links = headers([base, "</news>; rel=self", "</news2>; rel=self"])
        self.assertFalse(summarize(BASE, links)["pair"])
        self.assertFalse(
            summarize(BASE, headers([base, '</news>; rel=self; anchor="/different"']))[
                "pair"
            ]
        )

    def test_public_totals(self):
        r = json.loads(OUT.read_bytes())
        self.assertEqual(r["page_totals"]["documents"], len(r["html"]))
        self.assertEqual(
            r["by_alternate"]["documents"],
            sum(bool(p["alternates"]) for p in r["html"].values()),
        )
        self.assertEqual(r["all_feeds"]["documents"], 4)
        self.assertEqual(r["all_feeds"]["embedded_self"], 4)
        self.assertEqual(r["all_feeds"]["strict"], 0)
        self.assertEqual(r["all_feeds"]["relevant"], 1)
        self.assertTrue(r["feeds"]["wordpress"]["embedded"]["pair"])
        self.assertTrue(all(r["feeds"][k]["embedded"]["same_self"] for k in r["feeds"]))
        self.assertNotIn("https://", json.dumps(r))

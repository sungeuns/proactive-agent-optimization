"""Offline WebSub link audit for hand-selected public product news pages.

Never downloads, resolves or subscribes to a discovered URL. The saved output contains
counts and site labels only. This parser covers the specific observed document forms.
"""

import argparse
import json
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree as ET

OUT = Path(__file__).resolve().parents[1] / "results/sub-sources.json"
ATOM = "{http://www.w3.org/2005/Atom}"
BASE = "{http://www.w3.org/XML/1998/namespace}base"
# First eligible alternate per public HTML, with a post-hoc ordinary link comparison.
PAGES = {
    "woo": (
        "https://developer.woocommerce.com/",
        "https://developer.woocommerce.com/feed/",
    ),
    "shopify": (
        "https://shopify.dev/changelog",
        "https://shopify.dev/changelog/feed.xml",
    ),
    "wordpress": ("https://wordpress.com/blog/", "https://wordpress.com/blog/feed/"),
    "github": ("https://github.blog/changelog/", "https://blog.github.com/feed/"),
    "search": ("https://developers.google.com/search/blog", None),
}


def require(ok):
    if not ok:
        raise ValueError("Unexpected public document structure or counts")


def link_params(raw, sep):
    # Keep commas inside angle-bracket targets or quoted parameter values.
    start = 0
    delimiter = None
    escaped = False
    for i, ch in enumerate(raw):
        if escaped:
            escaped = False
        elif delimiter:
            if ch == delimiter:
                delimiter = None
            elif ch == "\\" and delimiter == '"':
                escaped = True
        elif ch == "<":
            delimiter = ">"
        elif ch == '"':
            delimiter = '"'
        elif ch == sep:
            yield raw[start:i].strip()
            start = i + 1
    require(not delimiter)
    yield raw[start:].strip()


def headers(fields):
    pairs = []
    for text in fields:
        for link in link_params(text, ","):
            path, *params = link_params(link, ";")
            require(path.startswith("<") and path.endswith(">"))
            attrs = {}
            for part in params:
                k, _, v = part.partition("=")
                attrs.setdefault(k.strip().lower(), v.strip().strip('"'))
            if "anchor" not in attrs:
                pairs.append((attrs.get("rel", ""), path[1:-1]))
    return pairs


def summarize(base, pairs):
    links = {"hub": [], "self": []}
    for rel, href in pairs:
        for k, found in links.items():
            if href and k in rel.lower().split():
                u = urljoin(base, href)
                parsed = urlsplit(u)
                if parsed.hostname and parsed.scheme in {"http", "https"}:
                    found.append(u)
    valid = len(links["self"]) == 1 and bool(links["hub"])
    return {
        "self": len(links["self"]),
        "hub": len(links["hub"]),
        "same_self": links["self"] == [base],
        "hubs_with_query": sum(bool(urlsplit(u).query) for u in links["hub"]),
        "pair": valid,
        "https_pair": valid
        and all(urlsplit(v).scheme == "https" for vs in links.values() for v in vs),
    }


class Head(HTMLParser):
    def __init__(self, base):
        super().__init__()
        self.base = base
        self.head = False
        self.pairs = []
        self.feeds = []
        self.anchors = []

    def handle_starttag(self, tag, attrs):
        if tag == "head":
            self.head = True
        if tag == "body":
            self.head = False
        a = dict(attrs)
        if not a.get("href"):
            return
        href = a["href"]
        if tag == "a" and not self.head and urlsplit(href).path.endswith("/feed.xml"):
            self.anchors.append(urljoin(self.base, href))
        if tag == "link" and self.head:
            rel = a.get("rel") or ""
            self.pairs.append((rel, href))
            if (
                "alternate" in rel.lower().split()
                and (a.get("type") or "").lower()
                in (
                    "application/rss+xml",
                    "application/atom+xml",
                )
                and "/comments/" not in urlsplit(href).path
            ):
                self.feeds.append(urljoin(self.base, href))

    def handle_endtag(self, tag):
        if tag == "head":
            self.head = False


def feed(base, raw):
    require(b"<!DOCTYPE" not in raw)
    root = ET.fromstring(raw)
    scope = urljoin(base, root.get(BASE, ""))
    if root.tag == "rss":
        require(len(root.findall("channel")) == 1)
        parent = root.find("channel")
        scope = urljoin(scope, parent.get(BASE, ""))
        kind = "rss"
    else:
        require(root.tag == ATOM + "feed")
        parent = root
        kind = "atom"
    pairs = []
    for link in parent.findall(ATOM + "link"):
        if link.get("href"):
            pairs.append(
                (
                    link.get("rel", ""),
                    urljoin(urljoin(scope, link.get(BASE, "")), link.get("href")),
                )
            )
    return kind, pairs


def inspect(base, raw, fields, is_feed=False):
    info = summarize(base, headers(fields))
    record = {"has_link": bool(fields), "http": info}
    if is_feed:
        record["type"], embedded = feed(base, raw)
    else:
        p = Head(base)
        p.feed(raw.decode("utf-8"))
        p.close()
        record.update(
            type="html", alternates=len(p.feeds), feed_xml_link=bool(p.anchors)
        )
        embedded = p.pairs
    body = summarize(base, embedded)
    record.update(
        embedded=body,
        strict=info["pair"] if fields else body["pair"],
        relevant=info["pair"] if info["hub"] or info["self"] else body["pair"],
    )
    return record, ([] if is_feed else p.feeds or p.anchors)


def read(folder, label, expected, is_feed):
    lines = (folder / (label + ".meta")).read_text().splitlines()
    responses = [i for i, line in enumerate(lines) if line.startswith("HTTP/")]
    require(responses)
    last = lines[responses[-1] :]
    require(last[0].split()[1] == "200")
    (final,) = [
        v.removeprefix("Final: ").strip() for v in last if v.startswith("Final: ")
    ]
    require(final == expected)
    (mime,) = [
        v.partition(":")[2].strip().lower().partition(";")[0]
        for v in last
        if v.lower().startswith("content-type:")
    ]
    require(
        mime
        in (
            {"application/rss+xml", "application/atom+xml", "application/xml"}
            if is_feed
            else {"text/html"}
        )
    )
    fields = [
        v.partition(":")[2].strip() for v in last if v.lower().startswith("link:")
    ]
    return inspect(final, (folder / (label + ".body")).read_bytes(), fields, is_feed)


def run(folder):
    pages = {}
    feeds = {}
    for key, (url, expected) in PAGES.items():
        final = "https://blog.github.com/changelog/" if key == "github" else url
        page, candidates = read(folder, key, final, False)
        pages[key] = page
        require(next(iter(candidates), None) == expected)
        if expected:
            feeds[key], _ = read(folder, key + "-feed", expected, True)

    def stats(records):
        return {
            "documents": len(records),
            "link_header": sum(r["has_link"] for r in records),
            "header_pair": sum(r["http"]["pair"] for r in records),
            "embedded_pair": sum(r["embedded"]["pair"] for r in records),
            "embedded_self": sum(r["embedded"]["self"] > 0 for r in records),
            "strict": sum(r["strict"] for r in records),
            "relevant": sum(r["relevant"] for r in records),
        }

    return {
        "html": pages,
        "feeds": feeds,
        "page_totals": stats(pages.values()),
        "by_alternate": stats([r for k, r in feeds.items() if pages[k]["alternates"]]),
        "all_feeds": stats(feeds.values()),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument(
        "--observe",
        action="store_true",
        help="Print only aggregate markings from a later capture",
    )
    args = cli.parse_args()
    result = run(args.folder)
    if args.observe:
        print(json.dumps(result, sort_keys=True, indent=2))
    else:
        require(result == json.loads(OUT.read_bytes()))
        print("Public discovery markings agree with the saved observations")

"""Make or inspect one public HTML exercise. No network requests or subscriptions."""

import argparse
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from . import perks, resend

START = '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>OfferWatch</title>'
SEP = "</head><body>"
END = "</body></html>"
PATH = re.compile(r"/[a-zA-Z0-9_./-]*")
REL = re.compile(
    r'\s*<([^<>,\s]+)>\s*;\s*rel\s*=\s*(?:"(hub|self)"|(hub|self))\s*', re.IGNORECASE
)


def check(ok):
    if not ok:
        raise ValueError("Check exact public scope, links and revision.")


def address(url, lab=False):
    check(
        type(url) is str
        and url.isascii()
        and 0 < len(url) < 512
        and all(32 < ord(c) < 127 for c in url)
    )
    parts = urlsplit(url)
    check(parts.scheme == ("http" if lab else "https"))
    if lab:
        check(
            parts.hostname == "127.0.0.1"
            and parts.port
            and parts.netloc == f"127.0.0.1:{parts.port}"
        )
    else:
        check(re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,63}", parts.netloc))
    check(PATH.fullmatch(parts.path) and not set(parts.path.split("/")) & {".", ".."})
    check(url == parts.scheme + "://" + parts.netloc + parts.path)
    return url


def links(topic, hub, *, lab=False):
    address(topic, lab)
    address(hub, lab)
    check(topic != hub)
    return {"self": topic, "hub": hub}


def headers(pair):
    return ", ".join(f'<{url}>; rel="{k}"' for k, url in pair.items())


def render(record, pair=None, typed=False):
    body = resend.render(*record, typed=typed)
    head = START
    if pair:
        check(pair.keys() == {"self", "hub"})
        links(pair["self"], pair["hub"], lab=pair["self"].startswith("http://"))
        head += "".join(f'<link rel="{k}" href="{v}">' for k, v in pair.items())
    return head + SEP + body + END


def read_page(html):
    check(type(html) is str and html.isascii() and len(html) <= perks.LIMIT)
    check(html.startswith(START) and html.endswith(END) and html.count(SEP) == 1)
    return resend.parse(html.split(SEP)[1][: -len(END)])


class Head(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items = []
        self.head = False
        self.closed = False

    def handle_starttag(self, tag, attrs):
        if tag == "head":
            check(not self.head and not self.closed)
            self.head = True
        if tag == "body":
            self.closed = True
        if self.head and not self.closed:
            check(tag not in ("base", "template", "noscript"))
            if tag == "link":
                row = dict(attrs)
                check(len(row) == len(attrs))
                rel = (row.get("rel") or "").lower()
                if rel in ("hub", "self"):
                    self.items.append((rel, row.get("href")))

    def handle_endtag(self, tag):
        if tag == "head":
            self.closed = True
            self.head = False


def discover(page, fields, html, allowed, *, lab=False):
    """Intentionally small profile. Never merge two metadata sources."""
    address(page, lab)
    address(allowed, lab)
    check(type(html) is str and len(html) <= perks.LIMIT and type(fields) is list)
    items = []
    if fields:
        for line in fields:
            check(type(line) is str and len(line) <= 4096)
            for part in line.split(","):
                m = REL.fullmatch(part)
                check(m)
                items.append(((m[2] or m[3]).lower(), m[1]))
    else:
        parser = Head()
        parser.feed(html)
        parser.close()
        items = parser.items
    check(len(items) == 2 and {k for k, _ in items} == {"hub", "self"})
    urls = {}
    for key, url in items:
        check(type(url) is str and url)
        if url.startswith("/"):
            check(
                not url.startswith("//")
                and PATH.fullmatch(url)
                and not set(url.split("/")) & {".", ".."}
            )
            url = urljoin(page, url)
        urls[key] = address(url, lab)
    check(
        urlsplit(urls["self"]).netloc == urlsplit(page).netloc
        and urls["hub"] == allowed
    )
    return links(urls["self"], urls["hub"], lab=lab)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest="cmd", required=True)
    build = sub.add_parser("publish")
    build.add_argument("seller", type=Path)
    build.add_argument("--campaign", required=True)
    build.add_argument("--revision", type=int, required=True)
    build.add_argument("--topic", required=True)
    build.add_argument("--typed", action="store_true")
    build.add_argument("--headers", action="store_true")
    inspect = sub.add_parser("inspect")
    inspect.add_argument("html", type=Path)
    inspect.add_argument("--page", required=True)
    inspect.add_argument("--link", action="append", default=[])
    for cmd in build, inspect:
        cmd.add_argument("--hub", required=True)
    args = parser.parse_args()
    try:
        if args.cmd == "publish":
            pair = links(args.topic, args.hub)
            record = (args.campaign, args.revision, perks.read(args.seller))
            text = render(record, pair, args.typed)
            print("Link: " + headers(pair) if args.headers else text)
        else:
            html = perks.raw(args.html)
            print(json.dumps(discover(args.page, args.link, html, args.hub)))
    except (OSError, ValueError, RecursionError):
        parser.error("Use the approved HTTPS hub and a single same-site public topic.")


if __name__ == "__main__":
    main()

"""Rank previously approved page numbers from local sitemap snapshots. No fetch or alert."""

import argparse
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
LIMIT = 2_000_000
CAP = 10000


def require(condition, why):
    if not condition:
        raise ValueError(why)


def site(link):
    require(
        isinstance(link, str)
        and 0 < len(link) < 2048
        and "\\" not in link
        and "#" not in link
        and all(32 < ord(ch) < 127 for ch in link),
        "Use absolute, escaped page URLs without fragments",
    )
    parts = urlsplit(link)
    require(
        parts.scheme in ("http", "https")
        and parts.hostname
        and re.fullmatch(r"[a-zA-Z0-9.-]+(?::[0-9]+)?", parts.netloc)
        and parts.username is None
        and (parts.port is None or parts.port > 0),
        "Use a single site without credentials",
    )
    return parts.scheme, parts.netloc.lower()


def scope(links):
    require(
        isinstance(links, list) and 0 < len(links) <= CAP,
        "Expected a local list of 1 to 10000 approved URLs",
    )
    hosts = {site(link) for link in links}
    require(
        len(hosts) == 1 and len(set(links)) == len(links), "Duplicate or mixed sites"
    )
    return hosts.pop()


def stamp(text):
    if text is None:
        return None
    if re.fullmatch(r"\d{4}-\d\d-\d\d", text):
        return date.fromisoformat(text).isoformat()
    require(
        re.fullmatch(
            r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)",
            text,
        ),
        "Use a calendar day or zoned timestamp with seconds",
    )
    try:
        return datetime.fromisoformat(text).astimezone(timezone.utc).isoformat()
    except OverflowError as exc:
        raise ValueError("Date outside supported range") from exc


def snapshot(raw, host):
    """Strict, bounded UTF-8 subset of a single urlset. Never follow loc values."""
    require(isinstance(raw, bytes) and 0 < len(raw) <= LIMIT, "Check XML file size")
    text = raw.decode("utf-8-sig")
    require("<!" not in text and "\0" not in text, "Only simple UTF-8 XML is supported")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError("Check sitemap XML") from exc
    require(root.tag == NS + "urlset" and len(root) <= CAP, "Expected one small urlset")
    data = {}
    for row in root:
        urls, times = row.findall(NS + "loc"), row.findall(NS + "lastmod")
        require(
            row.tag == NS + "url"
            and len(urls) == 1
            and len(times) <= 1
            and not any(len(n) for n in urls + times),
            "Check loc and lastmod entries",
        )
        link = urls[0].text
        require(site(link) == host and link not in data, "Duplicate or offsite page")
        data[link] = stamp((times[0].text or "") if times else None)
    return data


def changes(links, before, after):
    groups = {
        k: [] for k in ("changed", "added", "missing", "undated", "same_day", "same")
    }
    for n, link in enumerate(links, 1):
        if link not in after:
            key = "missing"
        elif link not in before:
            key = "added"
        elif None in (after[link], before[link]):
            key = "undated"
        elif before[link] != after[link]:
            key = "changed"
        else:
            key = "same_day" if len(after[link]) == 10 else "same"
        groups[key].append(n)
    return groups


class Queue:
    """Only a confirmed read consumes a pending change. Never infer a discount."""

    def __init__(self, links, before):
        self.host = scope(links)
        self.links = links.copy()
        self.last = before.copy()
        self.turn = 1
        self.pending = {}
        self.again = {}

    def plan(self, current, slots):
        require(type(slots) is int and slots > 0, "No page reads available")
        groups = changes(self.links, self.last, current)
        changed = set(groups["changed"] + groups["added"])
        size = len(self.links)
        order = [(self.turn - 1 + i) % size + 1 for i in range(size)]
        for n in order:
            if n in changed:
                self.pending[n] = None
        self.last = current.copy()
        chosen = {}
        for source, group in (
            ("changed", self.pending),
            ("recheck", self.again),
            ("rotation", order),
        ):
            for n in group:
                chosen.setdefault(n, source)
                if len(chosen) == slots:
                    return chosen
        return chosen

    def confirm(self, chosen, retry=()):
        """Pass only local page numbers actually read, retry only after a new quote."""
        for n in chosen:
            if not (type(n) is int and 1 <= n <= len(self.links)):
                raise ValueError("Unknown page")
            self.pending.pop(n, None)
            self.again.pop(n, None)
            if n == self.turn:
                self.turn = n % len(self.links) + 1
        for n in retry:
            require(n in chosen, "Unverified retry")
            self.again[n] = None


def read(path):
    with Path(path).open("rb") as source:
        data = source.read(LIMIT + 1)
    require(0 < len(data) <= LIMIT, "Check file size")
    return data


def audit(links, old, new, budget):
    require(type(budget) is int and budget >= 2, "Allow one directory and one page")
    host = scope(links)
    before, after = snapshot(old, host), snapshot(new, host)
    queue = Queue(links, before)
    chosen = queue.plan(after, budget - 1)
    groups = changes(links, before, after)
    return {
        "purpose": "page_checks_only",
        "counts": {key: len(values) for key, values in groups.items()},
        "planned": [{"line": n, "reason": reason} for n, reason in chosen.items()],
        "deferred": len(set(queue.pending) - chosen.keys()),
        "budget_used": 1 + len(chosen),
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("approved", help="One previously approved absolute URL per line")
    cli.add_argument("before")
    cli.add_argument("after")
    cli.add_argument("--budget", type=int, default=2)
    args = cli.parse_args()
    try:
        links = read(args.approved).decode("utf-8-sig").splitlines()
        result = audit(links, read(args.before), read(args.after), args.budget)
    except (OSError, ValueError):
        cli.error(
            "Check local files, unique same-site URLs, simple UTF-8 XML and budget >= 2."
        )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

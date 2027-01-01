"""Read-only replay of eight synthetic Atom documents through bundled SimplePie."""

import hashlib
import json
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement, tostring

from . import catch_renew_rulefeed_exports as exports
from .woo.runtime import LAB, PACKAGES, ROOT, cli_env

DATA = ROOT / "results/measured/catch-renew-rulerelay-atom.json"
PIN = "072812d63fc31fb40741c6a319a0e8e9490e555cb7520923ef34a01a9e910920"
READER = Path(__file__).with_suffix(".php")
BINARY = "046b40626243088856cfc16cabaa055011bbd356aa422843ae3be020e70da7cd"
# Original eight inputs derived from the JS RuleFeed.prepare packets.
SOURCE = "b243e45c810dd3a72afa357d2e1a07a7c3a3babdb066c04874cbc6622366a274"
FIRST = "2031-12-31T00:00:00Z"
SECOND = "2031-12-31T01:00:00Z"
KEY = "https://example.invalid/approved"
ATOM = "http://www.w3.org/2005/Atom"
HISTORY = "http://purl.org/syndication/history/1.0"
TOMBS = "http://purl.org/atompub/tombstones/1.0"


def need(ok):
    if not ok:
        raise ValueError("RuleRelay Atom observation mismatch")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def schedules():
    """Reconstruct this fixed two-file comparison without invoking Node."""
    data = exports.frozen()

    def utc(t):
        return datetime.fromtimestamp(t - data["offset"], timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

    def selected(stage):
        by_id = {}
        for key, row in exports.rows(data[stage]).items():
            if (
                row["enabled"] != "1"
                or row["conditions"] != "[]"
                or not row["date_from"]
            ):
                continue
            ids = json.loads(row["filters"])[0]["value"]
            tier = json.loads(row["bulk_adjustments"])["ranges"][0]
            if (
                list(map(int, ids)) == [data["product"]]
                and int(tier["from"]) == int(tier["to"]) == 2
            ):
                by_id[key] = (
                    int(tier["value"]),
                    utc(int(row["date_from"])),
                    utc(int(row["date_to"]) + 1),
                )
        return by_id

    a, b = selected("before"), selected("after")
    old, full, changed, removed = {}, {}, {}, []
    for i, key in enumerate(sorted(a.keys() | b.keys()), 1):
        name = f"R{i}"
        if key in a:
            old[name] = ["1", *a[key][1:]]
        if key in b:
            version = "2" if key in a and a[key] != b[key] else "1"
            full[name] = [version, *b[key][1:]]
            if full[name] != old.get(name):
                changed[name] = full[name]
        else:
            removed.append(name)
    return old, full, changed, removed


def fixtures():
    old, full, changed, dropped = schedules()

    def grouped(seq, entries):
        return {"schedule": [seq, sorted(v[1:] for v in entries.values())]}

    cases = [
        (old, [], FIRST),
        (full, [], SECOND),
        (changed, [], SECOND),
        (changed, dropped, SECOND),
        (grouped(1, old), [], FIRST),
        (grouped(2, full), [], SECOND),
        ({}, [], SECOND),
        (grouped(3, {}), [], SECOND),
    ]
    docs = []
    expected = []
    for entries, removed, stamp in cases:
        f = Element("feed", {"xmlns": ATOM, "xmlns:fh": HISTORY, "xmlns:at": TOMBS})
        SubElement(f, "title").text = "공개 행사"
        SubElement(f, "id").text = KEY
        SubElement(f, "link", {"rel": "self", "href": KEY})
        SubElement(f, "updated").text = stamp
        SubElement(SubElement(f, "author"), "name").text = "Lab"
        SubElement(f, "fh:complete")
        for alias, value in entries.items():
            entry = SubElement(f, "entry")
            SubElement(entry, "id").text = KEY + "/" + alias
            SubElement(entry, "title").text = alias
            SubElement(entry, "updated").text = (
                FIRST if value == old.get(alias) else stamp
            )
            SubElement(entry, "content", {"type": "text"}).text = json.dumps(
                value, separators=(",", ":")
            )
        for alias in removed:
            SubElement(f, "at:deleted-entry", {"ref": KEY + "/" + alias, "when": stamp})
        docs.append(tostring(f, encoding="utf-8", xml_declaration=True))
        expected.append({"complete": 1, "items": entries, "removed": removed})
    need(sha(b"".join(docs)) == SOURCE)
    return docs, expected


def capture():
    """Run only the pinned local PHP and bundled WP reader, never a service."""
    docs, _ = fixtures()
    base = LAB / "runtime/usr"
    php = base / "bin/php8.5"
    archive = LAB / "wordpress.zip"
    prefix = "wordpress/wp-includes/SimplePie/"
    need(sha(php.read_bytes()) == BINARY)
    need(sha(archive.read_bytes()) == PACKAGES["wordpress.zip"])
    with zipfile.ZipFile(archive) as z:
        files = {
            name
            for name in z.namelist()
            if name.startswith(prefix) and name.endswith(".php")
        }
        need(files == {str(p.relative_to(LAB)) for p in (LAB / prefix).rglob("*.php")})
        for name in files:
            need((LAB / name).read_bytes() == z.read(name))
    raw = subprocess.check_output(
        [
            php,
            "-n",
            "-d",
            f"extension_dir={base}/lib/php/20250925",
            "-d",
            "extension=iconv",
            "-d",
            "extension=mbstring",
            "-d",
            "extension=xml",
            "-d",
            "allow_url_fopen=0",
            "-d",
            "disable_functions=fsockopen,pfsockopen,stream_socket_client",
            READER,
            LAB / prefix / "autoloader.php",
        ],
        env=cli_env(LAB, base),
        cwd=LAB,
        input=json.dumps([d.decode() for d in docs]).encode(),
        timeout=15,
    )
    return json.loads(raw) | metadata(docs)


def metadata(docs):
    return {
        "exports_sha256": exports.PIN,
        "wordpress_sha256": PACKAGES["wordpress.zip"],
        "php_sha256": BINARY,
        "reader_sha256": sha(READER.read_bytes()),
        "inputs": [{"bytes": len(d), "sha256": sha(d)} for d in docs],
    }


def audit(result):
    docs, expected = fixtures()
    target = metadata(docs) | {
        "php": "8.5.4",
        "simplepie": "1.9.0",
        "documents": expected,
    }
    need(json.dumps(result, sort_keys=True) == json.dumps(target, sort_keys=True))
    rows = result["documents"]
    old, full, changed, marked = (row["items"] for row in rows[:4])
    removed = rows[3]["removed"]
    choices = {
        "missed": old,
        "replace": changed,
        "merge": old | changed,
        "merge_deletions": {
            k: v for k, v in (old | marked).items() if k not in removed
        },
        "origin": full,
    }
    counts = {}
    for name, items in choices.items():
        counts[name] = {
            "matched": sum(full.get(k) == v for k, v in items.items()),
            "missing": sorted(full.keys() - items.keys()),
            "obsolete": sorted(items.keys() - full.keys()),
            "outdated": sorted(
                k for k in full.keys() & items.keys() if full[k] != items[k]
            ),
        }
    grouped = [
        len(row["items"]["schedule"][1]) if "schedule" in row["items"] else None
        for row in rows[4:]
    ]
    return {"cases": counts, "grouped": grouped, "documents": len(rows)}


def compute(live=False):
    raw = DATA.read_bytes()
    need(sha(raw) == PIN)
    result = json.loads(raw)
    summary = audit(result)
    if live:
        need(audit(capture()) == summary)
    return summary


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--live"]):
        sys.exit("use no arguments or --live for the local SimplePie reader")
    print(json.dumps(compute(bool(sys.argv[1:])), sort_keys=True))

"""Synthetic appointment corrections, withdrawals, late copies and republishing."""

import argparse
import hashlib
import json
import re
import sqlite3
import subprocess
import xml.etree.ElementTree as ET
from contextlib import closing
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from .feed_identity import ANCHOR, BINS, CLI, HOME, NEWS, ROOT, require
from .woo.updates import MODULE, SUM
from .woo.updates_reader import BINARY, local, scan

REPORT = ROOT / "results/amend-feed.json"
ATOM = "http://www.w3.org/2005/Atom"
DELETED = "http://purl.org/atompub/tombstones/1.0"
KEY = HOME + "plan/OW-M1"
FEED = HOME + "feed"
DUE = {1: "11:00", 2: "10:00", 3: None, 4: "13:00"}
# The target event and the permanent negative control are unrelated.
READERS = ("blogwatcher", "newsboat", "reset")
TRACKS = {
    # Source versions visible at each poll, then the merchant's true version.
    "ordered": ((1, 2, 3, 4), (1, 2, 3, 4)),
    "late": ((1, 3, 2, 3, 4), (1, 3, 3, 3, 4)),
    "missed": ((1, 2, 2, 4), (1, 2, 3, 4)),
    "trim": ((1, 0, 2, 0, 3, 0, 4), (1, 1, 2, 2, 3, 3, 4)),
}
CASES = {
    "rss": ("omit", "edit", "redate", "events"),
    "atom": ("omit", "edit", "tombstone", "events"),
}


def scenarios():
    for fmt, policies in CASES.items():
        for policy in policies:
            for name, (polls, truth) in TRACKS.items():
                yield fmt, policy, name, [[n] if n else [] for n in polls], list(truth)
    for name in ("mixed", "tie"):
        yield (
            "atom",
            "tombstone",
            name,
            [[1], [2], [3, 2], [2, 3], [4, 3]],
            [1, 2, 3, 3, 4],
        )


def title(n):
    t = DUE[n]
    return f"OW-M1 v{n} " + (f"2032-04-10T{t}:00Z" if t else "cancelled")


def number(label):
    (n,) = [v for v in DUE if title(v) == label]
    return n


def iso(n):
    return f"2026-01-01T00:0{n}:00Z"


def fixture(fmt, policy, steps, tie=False):
    """Render only fixed in-project inputs. No URLs from operators or buyers."""
    require(policy in CASES[fmt])
    rows = []
    for n in [0, *steps]:
        link = KEY + (f"/v{n}" if policy == "events" else "") if n else ANCHOR
        label = title(n) if n else "Control"
        if n == 3 and policy == "omit":
            continue
        if n == 3 and policy == "tombstone":
            rows.append(
                f'<at:deleted-entry ref="{KEY}" when="{iso(2 if tie else 3)}"/>'
            )
            continue
        if fmt == "rss":
            when = n if not n or policy in ("events", "redate") else 1
            stamp = datetime(2026, 1, 1, 0, when, tzinfo=timezone.utc)
            rows.append(
                f"<item><title>{label}</title><link>{link}</link>"
                f'<guid isPermaLink="false">{link}</guid><description>{label}</description>'
                f"<pubDate>{format_datetime(stamp, usegmt=True)}</pubDate></item>"
            )
        else:
            rows.append(
                f'<entry><title>{label}</title><id>{link}</id><link href="{link}"/>'
                f'<content type="text">{label}</content><updated>{iso(n)}</updated></entry>'
            )
    if fmt == "rss":
        return (
            f'<rss version="2.0"><channel><title>Plan</title><link>{HOME}</link>'
            f"<description>Demo</description>{''.join(rows)}</channel></rss>"
        )
    stamp = max(steps, default=0)
    return (
        f'<feed xmlns="{ATOM}" xmlns:at="{DELETED}"><title>Plan</title><id>{FEED}</id>'
        f"<author><name>Lab</name></author><updated>{iso(stamp)}</updated>"
        f'<link rel="self" href="{FEED}"/>{"".join(rows)}</feed>'
    )


def reconcile(xml):
    """Only the synthetic single-ID Atom stream. Withdrawal wins at equal time."""
    current = None
    history = []
    for text in xml:
        source = ET.fromstring(text)
        require(source.findtext(f"{{{ATOM}}}id") == FEED)
        for entry in source:
            if (
                entry.tag == f"{{{ATOM}}}entry"
                and entry.findtext(f"{{{ATOM}}}id") == KEY
            ):
                stamp = entry.findtext(f"{{{ATOM}}}updated")
                target = DUE[number(entry.findtext(f"{{{ATOM}}}title"))]
            elif entry.tag == f"{{{DELETED}}}deleted-entry" and entry.get("ref") == KEY:
                stamp = entry.get("when")
                target = None
            else:
                continue
            at = datetime.fromisoformat(stamp)
            require(at.tzinfo is not None)
            if (
                current is None
                or at > current[0]
                or (at == current[0] and target is None)
            ):
                current = at, target
        require(current is not None)
        history.append(current[1])
    return history


def read_db(cache, query):
    with closing(sqlite3.connect(cache.as_uri() + "?mode=ro", uri=True)) as conn:
        return conn.execute(query).fetchall()


def blogwatcher(server, home, fmt, xml):
    home.mkdir()
    result = []
    path = f"/a/{fmt}.xml"
    mime = "application/atom+xml" if fmt == "atom" else "application/rss+xml"
    for i, text in enumerate(xml):
        server.pages[path] = mime, text
        server.log.clear()
        obs = scan(
            home,
            server.base,
            "a",
            i == 0,
            explicit=fmt + ".xml",
            canonical=HOME,
            multiple=True,
        )
        require(server.log == [[path, 200, len(text.encode())]])
        rows = read_db(
            home / ".blogwatcher/blogwatcher.db",
            "SELECT url,title,is_read FROM articles ORDER BY id",
        )
        require(
            sum(url == ANCHOR for url, _, _ in rows) == 1 and all(r[2] for r in rows)
        )
        links = {
            url[len(HOME) :]: number(label) for url, label, _ in rows if url != ANCHOR
        }
        unread = [links[k] for k in obs["links"] if HOME + k != ANCHOR]
        require(len(unread) <= 1)
        result.append({"new": unread, "saved": sorted(links.values())})
    return result


def newsboat(home, xml, reset):
    home.mkdir()
    src = home / "event.xml"
    (home / "urls").write_text(src.as_uri() + "\n")
    (home / "config").write_text(
        f'reset-unread-on-update "{src.as_uri()}"\n' if reset else ""
    )
    env = {
        "HOME": str(home),
        "LANG": "C.UTF-8",
        "PATH": "/usr/bin:/bin",
        "LD_LIBRARY_PATH": str(NEWS / "lib"),
        "TZ": "UTC",
    }

    def run(*args):
        return subprocess.run(
            [CLI, "-C", "config", "-u", "urls", "-c", "cache", *args],
            cwd=home,
            env=env,
            timeout=8,
            check=True,
            text=True,
            stdout=subprocess.PIPE,
        ).stdout

    def read():
        return read_db(
            home / "cache", "SELECT guid,url,title,unread FROM rss_item ORDER BY id"
        )

    result = []
    for text in xml:
        src.write_text(text)
        message = run("-x", "reload", "print-unread")
        rows = read()
        require(sum(url == ANCHOR for _, url, _, _ in rows) == 1)
        match = re.match(r"(\d+) unread", message)
        require(match is not None and int(match[1]) == sum(row[3] for row in rows))
        target = [
            (number(label), fresh) for _, url, label, fresh in rows if url != ANCHOR
        ]
        unread = [n for n, fresh in target if fresh]
        require(len(unread) <= 1)
        result.append({"new": unread, "saved": sorted(n for n, _ in target)})
        (home / "read").write_text("".join(row[0] + "\n" for row in rows))
        run("-I", "read")
        require(not any(row[3] for row in read()))
    return result


def replay(rows, ordered):
    active = 0
    history = []
    for row in rows:
        for n in row["new"]:
            if not ordered or n > active:
                active = n
        history.append(DUE[active])
    return history


def measure():
    version = subprocess.check_output(["go", "version", "-m", BINARY], text=True)
    require(f"mod\t{MODULE}\tv0.0.4\t{SUM}" in version)
    for path, expected in BINS.items():
        require(hashlib.sha256(path.read_bytes()).hexdigest() == expected)
    cases = []
    with TemporaryDirectory(prefix="ow-amend-") as tmp, local() as server:
        for i, (fmt, policy, name, polls, truth) in enumerate(scenarios()):
            root = Path(tmp) / str(i)
            root.mkdir()
            xml = [fixture(fmt, policy, steps, name == "tie") for steps in polls]
            rows = {
                "blogwatcher": blogwatcher(server, root / "blog", fmt, xml),
                "newsboat": newsboat(root / "newsboat", xml, False),
                "reset": newsboat(root / "reset", xml, True),
            }
            cases.append(
                {
                    "format": fmt,
                    "policy": policy,
                    "name": name,
                    "polls": polls,
                    "truth": truth,
                    "sha256": [hashlib.sha256(doc.encode()).hexdigest() for doc in xml],
                    "readers": rows,
                    "direct": reconcile(xml) if policy == "tombstone" else None,
                }
            )
    return {
        "blogwatcher": "0.0.4",
        "module_sum": SUM,
        "newsboat": "2.38.0",
        "cases": cases,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    data = measure()
    if args.save:
        REPORT.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n")
    elif data != json.loads(REPORT.read_bytes()):
        raise SystemExit("Recheck saved observations")
    print(
        len(data["cases"]),
        sum(len(row["polls"]) for row in data["cases"]) * len(READERS),
    )

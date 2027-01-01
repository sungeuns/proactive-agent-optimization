"""Replay synthetic RSS/Atom edits through two local, unmodified consumers."""

import argparse
import hashlib
import json
import re
import sqlite3
import subprocess
import tempfile
import zipfile
from contextlib import closing
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path

from .woo.runtime import LAB, PACKAGES, ROOT, binaries, cli_env

REPORT = ROOT / "results/feed-identity.json"
NEWS = ROOT / "artifacts/feed-identity/newsboat/usr"
CLI = NEWS / "bin/newsboat"
LIBRARY = NEWS / "lib/libstfl.so.0"
BINS = {
    CLI: "0b70bd5c8d9055f688cdab18ca456e71da53e03d7985ee66d409ee36bf8ca56b",
    LIBRARY: "268d7edce94ed3428a9d8478e58b6e8f57cc1cc164b83838c97cc450cd106633",
}
HOME = "https://offers.invalid/"
ANCHOR = HOME + "permanent"
# A fresh ID denotes a distinct announcement. 'body' changes just the price.
SINGLE = ("same", "id", "link", "title", "date", "body")
OFFER = ("body_date", "body_date_link", "body_date_id", "body_date_id_link")
LIFE = (0, 1, 1, None, 1, 0, 1, 2, 3, 3)
# Missed first sale appears only after its closing; do not mark anything read
# after enrollment. Also remove the item before and after repeating closure.
LATE = (0, 2, 1, None, 2, None, 3, 3)


def require(ok):
    if not ok:
        raise ValueError("Inconsistent local feed experiment")


def fields(case, revision):
    controls = case.split("_")
    identity = revision if "id" in controls else 0
    url = revision if "link" in controls else 0
    price = 90000 if "body" in controls and revision in (1, 3) else 105000
    caption = "Changed" if "title" in controls and revision else "UTC"
    when = revision if "date" in controls else 0
    return (
        HOME + "announcement/" + str(identity),
        HOME + "article/" + str(url),
        caption,
        f"KRW {price}",
        when,
    )


def fixture(fmt, case, rev):
    items = [(ANCHOR, ANCHOR, "Control", "Control", 0)]
    if rev is not None:
        items.append(fields(case, rev))
    rows = []
    for key, link, title, content, minute in items:
        stamp = datetime(2026, 1, 1, 0, minute, tzinfo=timezone.utc)
        if fmt == "rss":
            guid = (
                ""
                if case.startswith("omit_")
                else f'<guid isPermaLink="false">{key}</guid>'
            )
            rows.append(
                f"<item><title>{title}</title><link>{link}</link>{guid}"
                f"<description>{content}</description><pubDate>{format_datetime(stamp, usegmt=True)}</pubDate></item>"
            )
        else:
            rows.append(
                f'<entry><title>{title}</title><id>{key}</id><link href="{link}"/>'
                f'<content type="text">{content}</content><updated>{stamp:%Y-%m-%dT%H:%M:%SZ}</updated></entry>'
            )
    if fmt == "rss":
        return (
            f'<rss version="2.0"><channel><title>Sale</title><link>{HOME}</link>'
            f"<description>Test</description>{''.join(rows)}</channel></rss>"
        )
    return (
        f'<feed xmlns="http://www.w3.org/2005/Atom"><title>Sale</title><id>{HOME}feed</id>'
        "<author><name>Lab</name></author><updated>2026-01-01T00:04:00Z</updated>"
        f'<link rel="self" href="{HOME}feed"/>{"".join(rows)}</feed>'
    )


def scenarios():
    for fmt in ("rss", "atom"):
        controls = SINGLE + OFFER
        if fmt == "rss":
            controls += (
                "omit_same",
                "omit_body",
                "omit_link",
                "omit_body_date",
                "omit_body_date_link",
                "omit_title",
                "omit_date",
            )
        for case in controls:
            steps = LIFE if "body_date" in case else (0, 1)
            yield fmt, case, steps, [fixture(fmt, case, r) for r in steps]
        for case in OFFER:
            yield fmt, case, LATE, [fixture(fmt, case, r) for r in LATE]


def simplepie(data, folder):
    archive = LAB / "wordpress.zip"
    require(hashlib.sha256(archive.read_bytes()).hexdigest() == PACKAGES[archive.name])
    with zipfile.ZipFile(archive) as z:
        for name in z.namelist():
            if name.startswith("wordpress/wp-includes/SimplePie/"):
                z.extract(name, folder)
    base, _, php = binaries()
    process = subprocess.run(
        [*php, "-d", "allow_url_fopen=0", Path(__file__).with_suffix(".php")],
        input=json.dumps(data).encode(),
        cwd=folder,
        env=cli_env(folder, base),
        check=True,
        stdout=subprocess.PIPE,
        timeout=30,
    )
    version, entries = json.loads(process.stdout)
    require(version == "1.9.0" and len(data) == len(entries))
    return iter(entries)


def parse_history(reader, case, steps):
    default, forced = [], []
    for rev in steps:
        rows = next(reader)
        require(sum(r[2] == ANCHOR for r in rows) == 1)
        rows = [r for r in rows if r[2] != ANCHOR]
        if rev is None:
            require(not rows)
            default.append(None)
            forced.append(None)
            continue
        (item,) = rows
        key, link, title, body, _ = fields(case, rev)
        require(item[2:] == [link, title, body])
        require(all(isinstance(k, str) and k for k in item[:2]))
        if not case.startswith("omit_"):
            require(item[0] == key)
        default.append(item[0])
        forced.append(item[1])
    return {"simplepie": first_seen(default), "simplepie_content": first_seen(forced)}


def first_seen(keys):
    return [int(k is not None and k not in keys[:i]) for i, k in enumerate(keys)]


def newsboat(folder, xml, reset, pending):
    folder.mkdir()
    source = folder / "feed.xml"
    cache = folder / "cache"
    (folder / "urls").write_text(source.as_uri() + "\n")
    (folder / "config").write_text(
        f'reset-unread-on-update "{source.as_uri()}"\n' if reset else ""
    )
    env = {
        "HOME": str(folder),
        "LANG": "C.UTF-8",
        "PATH": "/usr/bin:/bin",
        "LD_LIBRARY_PATH": str(NEWS / "lib"),
        "TZ": "UTC",
    }

    def run(*args):
        return subprocess.run(
            [CLI, "-C", "config", "-u", "urls", "-c", "cache", *args],
            env=env,
            cwd=folder,
            timeout=8,
            text=True,
            check=True,
            stdout=subprocess.PIPE,
        ).stdout

    def db():
        with closing(sqlite3.connect(cache.as_uri() + "?mode=ro", uri=True)) as conn:
            return conn.execute(
                "SELECT guid,url,unread,content FROM rss_item ORDER BY id"
            ).fetchall()

    unread, counts, sales, pending_sales = [], [], [], []
    for i, text in enumerate(xml):
        source.write_text(text)
        observed = run("-x", "reload", "print-unread")
        rows = db()
        require(sum(r[1] == ANCHOR for r in rows) == 1)
        count = re.match(r"(\d+) unread", observed)
        require(count is not None and int(count[1]) == sum(r[2] for r in rows))
        targets = [r for r in rows if r[1] != ANCHOR]
        require(targets and (not i or all(not r[2] for r in rows if r[1] == ANCHOR)))
        unread.append(sum(r[2] for r in targets))
        counts.append(len(targets))
        sales.append(sum(r[3] == "KRW 90000" for r in targets))
        pending_sales.append(sum(r[2] for r in targets if r[3] == "KRW 90000"))
        if i and pending:
            continue
        # Mark read through the CLI. The database is opened read-only by our code.
        (folder / "read").write_text("".join(r[0] + "\n" for r in rows))
        run("-I", "read")
        require(all(not r[2] for r in db()))
    return {
        "unread": unread,
        "stored": counts,
        "sale_rows": sales,
        "sale_unread": pending_sales,
    }


def measure():
    for filename, sha in BINS.items():
        require(hashlib.sha256(filename.read_bytes()).hexdigest() == sha)
    results = []
    with tempfile.TemporaryDirectory(prefix="ow-feed-") as tmp:
        root = Path(tmp)
        reader = simplepie([x for *_, docs in scenarios() for x in docs], root)
        for i, (fmt, case, steps, docs) in enumerate(scenarios()):
            results.append(
                {
                    "format": fmt,
                    "changes": case,
                    "steps": steps,
                    "pending": steps == LATE,
                    "input_sha256": hashlib.sha256(
                        json.dumps(docs).encode()
                    ).hexdigest(),
                    **parse_history(reader, case, steps),
                    "newsboat": newsboat(
                        root / f"base-{i}", docs, False, steps == LATE
                    ),
                    "reset": newsboat(root / f"reset-{i}", docs, True, steps == LATE),
                }
            )
        require(next(reader, None) is None)
    return {
        "wordpress": "7.2",
        "simplepie": "1.9.0",
        "newsboat": "2.38.0",
        "observations": results,
    }


if __name__ == "__main__":
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument("--save", action="store_true")
    args = arg.parse_args()
    body = json.dumps(measure(), separators=(",", ":"), sort_keys=True) + "\n"
    if args.save:
        REPORT.write_text(body)
    elif body != REPORT.read_text():
        raise SystemExit("Feed results changed")
    else:
        print("Both readers matched the saved results")

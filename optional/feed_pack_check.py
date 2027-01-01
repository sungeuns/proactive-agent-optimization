"""Verify actual public change packs through a persistent CLI and a real parser."""

import argparse
import hashlib
import io
import json
import sqlite3
import subprocess
import zipfile
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.update_pack import package

from .feed_identity import BINS, CLI, NEWS, ROOT, require, simplepie

SOURCE = ROOT / "examples/updates.json"
REPORT = ROOT / "results/feed-pack-check.json"
TIMELINES = {"connected": (1, 2, 3, 4, 5, 5, 4, 5), "gap": (1, 5, 5), "new": (5, 5)}
CHANNELS = (("rss",), ("atom",), ("rss", "atom"), ("atom", "rss"))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def archives(example):
    prior = None
    for n in range(1, len(example["checks"]) + 1):
        data = example | {"checks": example["checks"][:n]}
        body = package(data, prior)
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            xml = {kind: archive.read(kind + ".xml") for kind in ("rss", "atom")}
        yield n, xml, {"zip": sha(body), **{kind: sha(x) for kind, x in xml.items()}}
        prior = data


def reference(data):
    # Independent oracle for the four changes in this frozen seller example.
    result = {}
    for serial, index in enumerate((0, 1, 3, 4), 1):
        row = data["checks"][index]
        url = f"{data['root']}events/{serial}.html"
        basis = "전" if row["before_coupon"] else "후"
        title = f"UTC · KRW {row['price']:,}"
        detail = f"KR 배송비 15,000원. 쿠폰 적용 {basis} 주문액이 100,000원 이상이면 무료입니다."
        epoch = int(
            datetime.fromisoformat(row["at"].replace("Z", "+00:00")).timestamp()
        )
        result[url] = (serial, title, detail, epoch)
    return result


def snapshots(raw, folder, expected):
    docs = [doc.decode() for pair in raw.values() for doc in pair.values()]
    observations = simplepie(docs, folder)
    result = {}
    for n, pair in raw.items():
        result[n] = {}
        for fmt in pair:
            serials = []
            for key, _, url, title, body in next(observations):
                number, label, detail, _ = expected[url]
                require((key, title, body) == (url, label, detail))
                serials.append(number)
            result[n][fmt] = serials
    require(next(observations, None) is None)
    return result


def follow(folder, feeds, schedule, raw, ids, expected):
    folder.mkdir()
    (folder / "config").touch()
    files = {fmt: folder / f"{fmt}.xml" for fmt in feeds}
    (folder / "urls").write_text("".join(f.as_uri() + "\n" for f in files.values()))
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
            cwd=folder,
            env=env,
            check=True,
            timeout=10,
            text=True,
            stdout=subprocess.PIPE,
        ).stdout

    def read():
        uri = (folder / "cache").as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            labels = db.execute("SELECT rssurl,title FROM rss_feed").fetchall()
            require(
                sorted(labels)
                == sorted((f.as_uri(), "OfferWatch") for f in files.values())
            )
            return db.execute(
                "SELECT guid,url,title,content,pubDate,unread FROM rss_item ORDER BY guid"
            ).fetchall()

    seen = set()
    trace = []
    for n in schedule:
        parsed = set()
        for fmt, path in files.items():
            path.write_bytes(raw[n][fmt])
            parsed.update(ids[n][fmt])
        count = int(run("-x", "reload", "print-unread").split()[0])
        rows = read()
        require(rows)
        pending = []
        for key, url, title, body, date, unread in rows:
            serial, label, detail, epoch = expected[url]
            require((url, label, detail, epoch) == (key, title, body, date))
            if unread:
                pending.append(serial)
        require(count == len(pending))
        trace.append(
            {
                "prefix": n,
                "stored": len(rows),
                "newsboat": pending,
                "simplepie_new": sorted(parsed - seen),
            }
        )
        seen.update(parsed)
        (folder / "read").write_text("".join(r[0] + "\n" for r in rows))
        run("-I", "read")
        require(all(r[-1] == 0 for r in read()))
    return trace


def measure():
    for path, digest in BINS.items():
        require(sha(path.read_bytes()) == digest)
    data = json.loads(SOURCE.read_bytes())
    expected = reference(data)
    raw, fingerprints = {}, []
    for n, xml, digests in archives(data):
        raw[n] = xml
        fingerprints.append(digests)
    with TemporaryDirectory(prefix="ow-pack-") as dest:
        root = Path(dest)
        parsed = snapshots(raw, root, expected)
        results = {}
        for i, feeds in enumerate(CHANNELS):
            key = "+".join(feeds)
            results[key] = {
                name: follow(
                    root / f"feeds-{i}-{name}", feeds, steps, raw, parsed, expected
                )
                for name, steps in TIMELINES.items()
            }
    return {
        "newsboat": "2.38.0",
        "simplepie": "1.9.0",
        "files": fingerprints,
        "parsed": list(parsed.values()),
        "trials": results,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    observation = json.dumps(measure(), sort_keys=True, separators=(",", ":")) + "\n"
    if args.save:
        REPORT.write_text(observation)
    elif observation != REPORT.read_text():
        raise SystemExit("Pack observation changed")
    else:
        print("Generated feeds matched saved observations")

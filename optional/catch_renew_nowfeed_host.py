"""Observe two pinned Hermes optional readers on synthetic local Atom files only."""

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement, tostring

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "results/measured/catch-renew-nowfeed-host.json"
LAB = ROOT / "artifacts/ow-nowfeed-adoption"
PIN = "72a5d3fb80b43b1cdb1740c2b939f88e29afbc9226e806bcfdb762e7a9f858e4"
COMMIT = "3158e0779add50282a6fa69e16e4eb2a26a9a623"
HASHES = {
    "devops/watchers/scripts/watch_rss.py": "a65a8b8ca7f0057be5c52385b413f5a7c5700b6a5ed4ab068d92e57d3ca472f0",
    "devops/watchers/scripts/_watermark.py": "1c362e220a9c29dde992d27d9d34b18776a9b3bc3c6c2c957683d2df97a61aff",
    "research/rss-feeds/scripts/feed.py": "231d9f084568803c51f5510338a50fa5ffe942ac4ad1397336e6abed8eb99dbe",
}
TOPIC = "https://shop.invalid/feed"
PRODUCT = "https://shop.invalid/pair"
TIMES = [f"2032-01-01T00:0{i}:00Z" for i in range(4)]
RUNS = {
    "default": [0, 1, 2, 3, 3],
    "uncapped": [0, 1, 2, 3, 3],
    "late": [2, 2],
    "raise_after": [0, 3, 3],
}


def need(ok):
    if not ok:
        raise ValueError("NowFeed reader mismatch")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def items(index):
    if index < 3:
        return [
            (
                "base" if index != 2 else "sale",
                PRODUCT,
                "Regular" if index == 0 else "A two now",
                "A2 192000" if index == 0 else "A2 172800",
            )
        ]
    return [
        (f"n{i}", f"https://shop.invalid/n{i}", f"News {i}", "Other")
        for i in range(1, 11)
    ] + [("later", PRODUCT, "A two again", "A2 176640")]


def atom(index):
    root = Element("feed", xmlns="http://www.w3.org/2005/Atom")
    SubElement(root, "id").text = TOPIC
    SubElement(root, "title").text = "NowFeed"
    SubElement(root, "updated").text = TIMES[index]
    SubElement(root, "link", rel="self", href=TOPIC)
    SubElement(SubElement(root, "author"), "name").text = "Lab"
    for key, url, title, summary in items(index):
        e = SubElement(root, "entry")
        SubElement(e, "id").text = "urn:example:" + key
        SubElement(e, "updated").text = TIMES[index]
        SubElement(e, "title").text = title
        SubElement(e, "link", rel="alternate", href=url)
        if key == "later":
            SubElement(e, "link", rel="related", href=TOPIC + "/help")
        SubElement(e, "summary").text = summary
    return tostring(root, encoding="utf-8", xml_declaration=True)


def metadata():
    return {
        "hermes": COMMIT,
        "sha256": HASHES,
        "documents": [sha(atom(i)) for i in range(4)],
        "runs": RUNS,
    }


def capture():
    """Only a copied, hash-checked script may run. State is per test, never the user's."""
    LAB.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=LAB) as temp:
        d = Path(temp)
        for path, digest in HASHES.items():
            raw = (
                Path.home() / ".hermes/hermes-agent/optional-skills" / path
            ).read_bytes()
            need(sha(raw) == digest)
            (d / Path(path).name).write_bytes(raw)
        source = d / "sample.atom"
        env = {
            "HOME": temp,
            "HERMES_HOME": temp,
            "WATCHER_STATE_DIR": temp,
            "TMPDIR": temp,
            "LANG": "C.UTF-8",
        }

        def run(index, *args):
            source.write_bytes(atom(index))
            return subprocess.check_output(
                [sys.executable, "-I", "-B", "-S", *args], cwd=d, env=env, timeout=8
            ).decode()

        read = []
        for i in range(4):
            result = json.loads(run(i, "feed.py", "read", source.as_uri(), "--json"))
            need(result.pop("url") == source.as_uri())
            read.append(result)
        runs = {}
        for name, sequence in RUNS.items():
            runs[name] = []
            for turn, index in enumerate(sequence):
                flags = (
                    ["--max", "0", "--with-summary"]
                    if name == "uncapped" or (name == "raise_after" and turn == 2)
                    else []
                )
                out = run(
                    index,
                    "watch_rss.py",
                    "--name",
                    name,
                    "--url",
                    source.as_uri(),
                    *flags,
                )
                wm = json.loads((d / (name + ".json")).read_text())
                need(wm["first_run"] is False)
                runs[name].append({"stdout": out, "seen": sorted(wm["seen_ids"])})
        return metadata() | {"read": read, "watch": runs}


def audit(result):
    need(result.keys() == metadata().keys() | {"read", "watch"})
    for k, v in metadata().items():
        need(result[k] == v)
    need(result["watch"].keys() == RUNS.keys())
    for index, doc in enumerate(result["read"]):
        expected = [
            {
                "title": title,
                "link": url,
                "published": TIMES[index].replace("Z", "+00:00"),
                "author": "",
                "summary": summary,
            }
            for key, url, title, summary in items(index)
        ]
        need(doc == {"title": "NowFeed", "format": "atom", "entries": expected})
    need(len(result["read"]) == 4)
    counts = {}
    for name, order in RUNS.items():
        counts[name] = []
        ids = set()
        for turn, (index, row) in enumerate(
            zip(order, result["watch"][name], strict=True)
        ):
            entries = items(index)
            fresh = [e for e in entries if turn and e[0] not in ids]
            ids.update(e[0] for e in entries)
            extra = name == "uncapped" or (name == "raise_after" and turn == 2)
            if not extra:
                fresh = fresh[:10]
            blocks = []
            for key, url, title, summary in fresh:
                destination = TOPIC + "/help" if key == "later" else url
                blocks.append(
                    "## "
                    + title
                    + "\n"
                    + destination
                    + ("\n\n" + summary if extra else "")
                )
            text = "\n\n".join(blocks) + ("\n" if blocks else "")
            need(
                row == {"seen": sorted("urn:example:" + i for i in ids), "stdout": text}
            )
            counts[name].append(text.count("## "))
    return {
        "entries": [len(doc["entries"]) for doc in result["read"]],
        "emitted": counts,
    }


def compute(live=False):
    raw = DATA.read_bytes()
    need(sha(raw) == PIN)
    frozen = json.loads(raw)
    report = audit(frozen)
    if live:
        need(capture() == frozen)
    return report


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--live"]):
        sys.exit("use no arguments or --live for pinned local scripts")
    print(json.dumps(compute(bool(sys.argv[1:])), sort_keys=True))

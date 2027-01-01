"""Opt-in, sequential CC0 Coles prefix fetch. No retail site or arbitrary URL."""

import argparse
import hashlib
import json
import re
import time
import urllib.request
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "artifacts/renew-unseen"
PLAN = ROOT / "research/catch-renew-unseen-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-unseen.json"
PIN = "abefee5cfa44569a9f41736b18b619e3807057447036f11059203d32135788c7"
FIRST_PIN = "19e40c1cdfaed132f38012224c7b81df3d3b36fac37a28bbb99b3a42d182a674"
SITE = "https://pub.libre.net.au/datasets/coles-raw-prices/"
LIMIT = 524288
SECONDS = (
    0,
    0,
    0,
    0,
    0,
    11,
    8,
    11,
    11,
    11,
    11,
    11,
    11,
    7,
    11,
    0,
    3,
    11,
    46,
    12,
    12,
    10,
)
DAYS = tuple((date(2024, 5, 16) + timedelta(days=2 * i)).isoformat() for i in range(22))


def check(test):
    if not test:
        raise ValueError("Unexpected public archive input")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def source(day):
    i = DAYS.index(day)
    timepart = "13:26:46" if day == "2024-06-21" else f"05:00:{SECONDS[i]:02}"
    stamp = f"{day}T{timepart}+10:00"
    path = stamp.replace(":", "%3A").replace("+", "%2B") + ".jsonl.zst"
    return SITE + path, DATA / f"coles-{day}.zst.part"


class DirectOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("Redirect not permitted")


def retrieve(url, partial):
    check(url in ({source(day)[0] for day in DAYS} if partial else {SITE + "LICENSE"}))
    headers = {"Accept-Encoding": "identity"}
    if partial:
        headers["Range"] = f"bytes=0-{LIMIT - 1}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.build_opener(DirectOnly).open(req, timeout=25) as r:
        check(
            r.url == url and r.headers.get("Content-Encoding", "identity") == "identity"
        )
        if partial:
            check(
                r.status == 206
                and re.fullmatch(
                    rf"bytes 0-{LIMIT - 1}/[1-9][0-9]*",
                    r.headers.get("Content-Range", ""),
                )
            )
            blob = r.read(LIMIT + 1)
            check(len(blob) == LIMIT and blob.startswith(b"\x28\xb5\x2f\xfd"))
        else:
            check(r.status == 200)
            blob = r.read(8193)
            check(0 < len(blob) <= 8192 and b"CC0 1.0 Universal" in blob)
        return blob


def fetch():
    check(sha(PLAN.read_bytes()) == PIN and DATA.resolve() == DATA)
    DATA.mkdir(exist_ok=True)
    raw_doc = OUT.read_bytes()
    check(
        sha(raw_doc)
        == "0891f335a84db199b84270f9cd0eca4e77f6af5e3e00bbc31f3cd1f7695325f7"
    )
    manifest = json.loads(raw_doc)
    expected = {r["url"]: r["sha256"] for r in manifest.get("inputs", [])}
    if expected:
        expected[SITE + "LICENSE"] = manifest["license"]
    entries = [(SITE + "LICENSE", DATA / "LICENSE"), *(source(d) for d in DAYS)]
    for i, (url, path) in enumerate(entries):
        check(path.resolve() == path)
        if path.exists():
            raw = path.read_bytes()
        else:
            raw = retrieve(url, bool(i))
            check(not expected or sha(raw) == expected[url])
            with path.open("xb") as f:
                f.write(raw)
            time.sleep(0.5)
        check(not expected or sha(raw) == expected[url])
        if i:
            check(len(raw) == LIMIT)
        else:
            check(b"CC0 1.0 Universal" in raw)
        print(path.name, len(raw), sha(raw)[:12], flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--fetch", action="store_true")
    if cli.parse_args().fetch:
        fetch()
    else:
        print("Opt-in only: --fetch", len(DAYS), "prefixes of", LIMIT, "bytes")

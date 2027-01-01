"""Verify anonymous intraday panel counts or rebuild them from the research archive."""

import argparse
import hashlib
import json
import subprocess
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.sale_times import require, unique

ROOT = Path(__file__).resolve().parents[1]
ZIP = ROOT / "artifacts/patrol-amazon.tar.gz"
OUT = ROOT / "results/patrol-hour.json"
PLAN = ROOT / "research/patrol-hour-plan.ko.md"
REDUCER = ROOT / "optional/patrol_hour.cpp"
SOURCE = "https://personalization.ccs.neu.edu/Projects/Amazon/"
SHA = "e966dad169d43adf65afc2c453f703546526887aa5ec1a77e4ec64472f9a43cd"
PLAN_SHA = "bea917ffd8a6f3bcdf0075182908b69784d23d45f0d7389805b0d127ae10f841"
SECOND = ROOT / "research/patrol-publish-plan.ko.md"
SECOND_SHA = "319ff79207577c0fde5938ae1c2abfcb48aa82ba7a832788953ce24f458f6f92"
PIN = "b1578cbd2f2d4a7aac71b024c0e1dfc31ee682e8cfa4b2e9f2fa113c3ff6580b"
INTERVALS = (2, 4, 6, 12, 24)
STAT = "hits shipping mixed closed singleClosed delayed hourlyChecks changeChecks changeHits previousChecks previousHits products topProduct sellers topSeller markChecks markHits lowChecks lowHits"
ATTR = (
    "rows malformed products firstDay lastDay hours offers invalid duplicates conflicts"
)
ELIG = "anchors missing invalid changed complete edits drops lows steps shippingEdits"


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def parse(text):
    out = {"full": {}, "paper": {}}
    for line in text.splitlines():
        fields = line.split()
        if fields[0] == "source":
            out["source"] = dict(zip(ATTR.split(), map(int, fields[1:]), strict=True))
            continue
        section = out[fields[0]]
        if fields[1] == "counts":
            section["counts"] = dict(
                zip(ELIG.split(), map(int, fields[2:]), strict=True)
            )
            continue
        part = section.setdefault(fields[1], {})
        values = list(map(int, fields[3:]))
        if fields[2] == "summary":
            part.update(dict(zip(STAT.split(), values, strict=True)))
        else:
            part.setdefault("schedule", {})[fields[2]] = values
    return out


def package(entries):
    return {
        "credit": "Chen, Mislove and Wilson (WWW 2016), An Empirical Analysis of Algorithmic Pricing on Amazon Marketplace. Derived hourly counts, no offer rows.",
        "source": SOURCE,
        "sourceSHA": SHA,
        "planSHA": PLAN_SHA,
        "followupSHA": SECOND_SHA,
        "reducerSHA": digest(REDUCER),
        "files": entries,
    }


def check(entry):
    require(set(entry) == {"source", "full", "paper"})
    meta = entry["source"]
    require(meta["rows"] >= meta["offers"] >= meta["hours"] >= meta["products"] > 0)
    for scope in ("full", "paper"):
        sect = entry[scope]
        n = sect["counts"]
        require(
            n["anchors"] == n["missing"] + n["invalid"] + n["changed"] + n["complete"]
        )
        require(
            24 * n["complete"]
            >= n["edits"]
            >= n["drops"]
            >= n["lows"]
            >= n["steps"]
            >= 0
        )
        require(n["edits"] >= n["shippingEdits"] >= 0)
        last = n["complete"]
        for pct in ("1", "5", "10"):
            s = sect[pct]
            h = s["hits"]
            require(last >= h >= s["shipping"] + s["mixed"] >= 0)
            require(h == s["markHits"] == s["lowHits"] <= n["steps"])
            require(
                h <= s["lowChecks"] <= n["lows"]
                and h <= s["markChecks"] <= s["hourlyChecks"]
            )
            last = h
            require(0 <= s["singleClosed"] <= s["closed"] <= h)
            require(0 <= s["delayed"] <= h - s["singleClosed"])
            require(h <= s["hourlyChecks"] <= 24 * n["complete"])
            for k in ("change", "previous"):
                require(
                    0 <= s[k + "Hits"] <= h
                    and s[k + "Hits"] <= s[k + "Checks"] <= 24 * n["complete"]
                )
            for k in ("Product", "Seller"):
                require(0 <= s["top" + k] <= h and 0 <= s[k.lower() + "s"] <= h)
            for step in INTERVALS:
                a = s["schedule"][str(step)]
                require(len(a) == step and all(0 <= x <= h for x in a))
                require(sum(a) >= h)
                if step == 2:
                    require(sum(a) == h + s["delayed"])
                if step in (4, 12, 24):
                    fine = s["schedule"][str(step // 2)]
                    for i, val in enumerate(fine):
                        require(max(a[i :: len(fine)]) <= val <= sum(a[i :: len(fine)]))
    require(entry["paper"]["counts"]["complete"] <= entry["full"]["counts"]["complete"])


def compile_reducer(folder):
    binary = Path(folder) / "hour"
    subprocess.run(
        [
            "g++",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-std=c++17",
            "-O3",
            REDUCER,
            "-o",
            binary,
        ],
        check=True,
    )
    return binary


def reduce(binary, index, stream):
    with subprocess.Popen(
        [binary, str(index)], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as tool:
        try:
            while chunk := stream.read(512 * 1024):
                tool.stdin.write(chunk)
        finally:
            tool.stdin.close()
        result = tool.stdout.read().decode("ascii")
        require(tool.wait() == 0)
    return parse(result)


def compute():
    require(digest(ZIP) == SHA)
    entries = {}
    with TemporaryDirectory() as temp:
        binary = compile_reducer(temp)
        with subprocess.Popen(["pigz", "-dc", ZIP], stdout=subprocess.PIPE) as source:
            try:
                with tarfile.open(
                    fileobj=source.stdout, mode="r|", bufsize=262144
                ) as files:
                    for f in files:
                        if f.name not in ("crawl1.txt", "crawl2.txt"):
                            continue
                        key = f.name[5]
                        require(key not in entries and f.isfile())
                        entries[key] = reduce(binary, key, files.extractfile(f))
                        check(entries[key])
                while source.stdout.read(524288):
                    pass
            finally:
                source.stdout.close()
            require(source.wait() == 0)
    require(set(entries) == {"1", "2"})
    return package(entries)


def load():
    require(digest(SECOND) == SECOND_SHA)
    require(digest(PLAN) == PLAN_SHA and digest(OUT) == PIN)
    value = json.loads(OUT.read_text(), object_pairs_hook=unique)
    require(set(value["files"]) == {"1", "2"} and package(value["files"]) == value)
    for e in value["files"].values():
        check(e)
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crosscheck", action="store_true")
    args = parser.parse_args()
    p = load()
    if args.crosscheck:
        require(compute() == p)
    for key, e in p["files"].items():
        s = e["full"]["5"]
        print(key, e["full"]["counts"]["complete"], s["hits"], max(s["schedule"]["24"]))


if __name__ == "__main__":
    main()

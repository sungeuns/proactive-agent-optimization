"""Compare independent iCalendar snapshots with an intentionally bundled control."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from collections import Counter
from itertools import permutations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "optional/lantern_chime_reader.mjs"
PLAN = ROOT / "research/lantern-chime-reader-plan.ko.md"
REPORT = ROOT / "results/lantern-chime-reader.json"
MODULES = ROOT / "artifacts/lantern-chime-reader/node_modules"
ZONES = ("UTC", "Asia/Seoul", "America/New_York")
UID = "ow-LEAD-B@shop.invalid"
WHEN = {"1": "060000", "2": "053000", "3": "054500", "4": "054500", "X": "054500"}
PIN = "1e2b2ee58d166c7d9dda31f71bf8f5570781cea89ddfe0f9639b8b68392bb4ac"


def check(ok):
    if not ok:
        raise ValueError("Mismatch in Chime reader evidence")


def dump(x):
    return (json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n").encode()


def sha(b):
    return hashlib.sha256(b).hexdigest()


def fields(key):
    return (
        UID,
        3 if key == "X" else int(key),
        WHEN[key],
        "CANCELLED" if key in ("4", "X") else "CONFIRMED",
        "Check price",
    )


def calendar(keys):
    parts = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//OfferWatch//Chime 1//EN"]
    for key in keys:
        uid, seq, at, status, summary = fields(key)
        parts += [
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"SEQUENCE:{seq}",
            "DTSTAMP:20300512T050000Z",
            f"DTSTART:20300512T{at}Z",
            f"STATUS:{status}",
            f"SUMMARY:{summary}",
            "END:VEVENT",
        ]
    return "\r\n".join([*parts, "END:VCALENDAR", ""])


def dictionary():
    out = {}
    for key in WHEN:
        uid, seq, at, status, summary = fields(key)
        instant = f"2030-05-12T{at[:2]}:{at[2:4]}:{at[4:]}.000Z"
        out[key] = [
            uid,
            seq,
            "2030-05-12T05:00:00.000Z",
            instant,
            status,
            summary,
            instant,
        ]
    return out


def orders(keys):
    return sorted(
        {"".join(r) for repeat in ("", *keys) for r in permutations(keys + repeat)}
    )


def cases():
    return orders("123") + orders("1234") + ["3X", "X3"]


def control(items):
    """The host sees one complete, authenticated update at a time."""
    current = None
    for item in items:
        if current is None or fields(item)[1] > fields(current)[1]:
            current = item
        elif fields(item)[1] == fields(current)[1] and item != current:
            return "hold"
    return current


def count(rows, latest):
    """Count final-state and transient errors independently of parser structure."""
    totals = Counter()
    for key in orders("123" if latest == "3" else "1234"):
        indexed, all_rows, snap_a, snap_b = rows[key]
        check(snap_a == snap_b == key and all_rows == key)
        totals["sets"] += 1
        totals["snapshots"] += len(key)
        totals["bundled_index"] += indexed == latest
        totals["bundled_components"] += len(all_rows)
        totals["latest_seq"] += control(snap_a) == latest
        totals["last_arrival"] += snap_a[-1] == latest
        # All DTSTAMPs in this controlled fixture are identical.
        totals["strict_newer_stamp"] += snap_a[0] == latest
        totals["later_stale"] += any(
            max(snap_a[:i]) > v for i, v in enumerate(snap_a) if i
        )
        # Delete-on-cancel does not keep a tombstone for a stale later snapshot.
        old = None
        for event in snap_a:
            if old is None or event > old:
                old = None if event == "4" else event
        totals["drop_cancel"] += old == ("3" if latest == "3" else None)
    return dict(totals)


def sources():
    return {
        "script": sha(SCRIPT.read_bytes()),
        "plan": sha(PLAN.read_bytes()),
        "inputs": sha(dump([calendar(k) for k in cases()])),
    }


def packages():
    lock = json.loads((MODULES.parent / "package-lock.json").read_text())["packages"]
    result = {}
    for key, info in lock.items():
        if not key:
            continue
        name = key.removeprefix("node_modules/")
        check(
            name
            in {
                "ical.js",
                "node-ical",
                "rrule-temporal",
                "temporal-polyfill",
                "temporal-spec",
                "temporal-utils",
            }
        )
        check(info["resolved"].startswith("https://registry.npmjs.org/" + name + "/-/"))
        folder = MODULES / name
        check(folder.resolve() == folder and folder.is_dir())
        digests = {}
        for path in sorted(folder.rglob("*")):
            check(path.resolve() == path)
            if path.is_file():
                digests[str(path.relative_to(folder))] = sha(path.read_bytes())
        result[name] = {
            "version": info["version"],
            "archive": info["integrity"],
            "files": sha(dump(digests)),
        }
    check(len(result) == 6)
    return result


def measure(pins):
    check(packages() == pins)
    stream = []
    for item in cases():
        stream.extend(calendar(key) for key in (item, *item))
    known = {dump(row): key for key, row in dictionary().items()}
    observed = None
    zones = {}
    adjacent = {}
    node = shutil.which("node")
    check(node is not None)
    for zone in ZONES:
        proc = subprocess.run(
            [
                node,
                "--permission",
                f"--allow-fs-read={SCRIPT.parent}",
                f"--allow-fs-read={MODULES}",
                str(SCRIPT),
            ],
            cwd=ROOT,
            env={"TZ": zone, "PATH": os.defpath},
            input=dump({"inputs": stream, "boundary": [calendar("3"), calendar("4")]}),
            capture_output=True,
            timeout=30,
            check=True,
        )
        doc = json.loads(proc.stdout)
        adjacent[zone] = doc["adjacent"]
        check(doc["zone"] == zone and doc["version"] == "v24.19.0")
        rows = {}
        iterator = iter(doc["observed"])
        for item in cases():
            a, b = next(iterator)
            separate = [next(iterator) for _ in item]
            check(all(len(l) == len(r) == 1 for l, r in separate))
            reads = [a, b, [l[0] for l, _ in separate], [r[0] for _, r in separate]]
            rows[item] = ["".join(known[dump(v)] for v in channel) for channel in reads]
        check(next(iterator, None) is None)
        check(observed is None or observed == rows)
        observed = rows
        zones[zone] = sha(dump(rows))
    check(packages() == pins)
    return {
        "packages": pins,
        "runtime": "v24.19.0",
        "zones": zones,
        "adjacent": adjacent,
        "fields": dictionary(),
        "rows": observed,
        "sources": sources(),
        "counts": {k: count(observed, k) for k in "34"},
    }


def verify(doc):
    check(doc["sources"] == sources() and doc["runtime"] == "v24.19.0")
    check(doc["fields"] == dictionary())
    rows = doc["rows"]
    check(set(rows) == set(cases()))
    check(doc["zones"] == {zone: sha(dump(rows)) for zone in ZONES})
    expected_bounds = []
    for key in "34":
        _, seq, _, stamp, status, _, _ = dictionary()[key]
        one = [[status, seq, stamp]]
        expected_bounds.append([one, one, [], []])
    check(doc["adjacent"] == dict.fromkeys(ZONES, expected_bounds))
    for k, channels in rows.items():
        expected = max(k, key=lambda x: fields(x)[1]) if "X" not in k else k[-1]
        check(channels == [expected, k, k, k])
    check(doc["counts"] == {k: count(rows, k) for k in "34"})
    check(control("3X") == control("X3") == "hold")
    return doc["counts"]


def load():
    raw = REPORT.read_bytes()
    check(sha(raw) == PIN)
    doc = json.loads(raw)
    check(dump(doc) == raw)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    data = load()
    print(verify(data))
    if args.replay:
        check(dump(measure(data["packages"])) == dump(data))

"""Isolated same-time HTML and JSON-LD notification replay on two price samples."""

import argparse
import json
import subprocess
from collections import Counter
from itertools import groupby
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_external as ext
from .receipt_browser import installed

sha, check, encode = ext.sha, ext.check, ext.encode
ARCHIVE = ext.ROOT / "artifacts/renew-notice"
JS = Path(__file__).with_suffix(".cjs")
OUT = ext.OUTPUT.with_name("catch-renew-notice.json")
PLANS = {
    "notice": "1c480302da2d4b03a4b16b01d5a895bc4a9e359d84b03d890c8cb9301e1fe8b1",
    "notice-supplement": "73d9540a8f85314c4759b69e854032f42fab2f6a7ff302825b8621713a02cb65",
}
DATA = {
    "schedule": (
        20,
        "c5df7b67564969caf8550589df10485fb95fc5f23b52c48a50326a8816b853e6",
        "a3efcf2868429f7f36ea3a5ea5e5cd9dddb16f73fab45ff4319f1ae9dfdbf715",
    ),
    "supplement": (
        34,
        "02d0f4df19272a4a27c7a5b09b116e79f956188ae88478e52e0eb176584486e8",
        "827d3bedb81560648b4a7dd85cf8f0975338ad5edf0c42726317204fc5150c52",
    ),
}
RESULT = "532521fe6574a07eb75443ae5c29213f678d8d7bcc46dc7433da64fadecf7b30"
GAPS = (14, 7, 10)
ARMS = ("html", "json", "past_html", "past_json")
POLICIES = ("price", "drop", "middle", "history", "local")
LIMITS = (1, 4, 16, 32)


def load(name):
    from compression import zstd

    count, schedule_hash, blobs_hash = DATA[name]
    schedule = json.loads((ARCHIVE / (name + ".json")).read_bytes())
    check(len(schedule) == count and sha(encode(schedule)) == schedule_hash)
    rows, metadata, parts = [], [], []
    with patch.object(ext, "SCHEDULE", schedule):
        for day in sorted(schedule):
            url, filename = ext.source(day)
            blob = (ARCHIVE / filename).read_bytes()
            check(len(blob) == ext.RANGE)
            parts.append(blob)
            raw = zstd.ZstdDecompressor().decompress(blob, max_length=48 * 1024 * 1024)
            check(len(raw) < 48 * 1024 * 1024)
            lines = raw.split(b"\n")[:-1]
            prices, _, rec = ext.parse_coles(lines, day)
            # Date-only filenames do not provide the observation clock.
            del rec["start"], rec["end"]
            metadata.append(
                dict(
                    day=day,
                    url=url,
                    file=filename,
                    sha256=sha(blob),
                    lines=len(lines),
                    **rec,
                )
            )
            rows.append(prices)
    check(sha(b"".join(parts)) == blobs_hash)
    return {"schedule": schedule, "files": metadata}, rows


def watch(position, values):
    if not all(values):
        return None
    check(values[0] > 0)
    # A seller can compute this streaming summary before any private cap is known.
    stamp = price = 0
    for i, v in enumerate(values[:-1]):
        if v < 0:
            stamp, price = i, -v
    return [
        position,
        values[0],
        values[-1],
        stamp,
        price,
        values[(len(values) - 1) // 2],
    ]


def choose(cards, policy):
    candidates = []
    for pos, cap, v, stamp, price, mid in cards:
        if not 0 < v <= cap:
            continue
        if policy == "drop" and v >= cap:
            continue
        if policy == "middle" and not v < -mid:
            continue
        if policy in ("history", "local") and not (stamp > 0 and v < price):
            continue
        candidates.append((v - cap, pos))
    return [pos for _, pos in sorted(candidates)]


def oracle(values):
    if not all(values) or not 0 < values[-1] <= values[0]:
        return False
    for prior in reversed(values[1:-1]):
        if prior < 0:
            return values[-1] < -prior
    return False


def audit_panel(panels, gap):
    table = {
        p: {
            str(n): Counter(selected=0, hits=0, outside=0, covered=0, quiet=0)
            for n in LIMITS
        }
        for p in POLICIES
    }
    totals = Counter(
        enrolled=0, complete=0, empty=0, lists=0, target_lists=0, eligible=0
    )
    batches = []
    tickets = []
    for start in range(len(panels) - gap):
        initial = panels[start]
        names = sorted(
            (k for k, v in initial.items() if v > 0), key=lambda k: sha(encode(k))
        )[:512]
        groups = []
        for base in range(0, len(names), 32):
            cards = []
            truth = []
            local = []
            for pos, sku in enumerate(names[base : base + 32], 1):
                values = [
                    panel.get(sku, 0) for panel in panels[start : start + gap + 1]
                ]
                totals["enrolled"] += 1
                card = watch(pos, values)
                if card is None:
                    continue
                cards.append(card)
                if oracle(values):
                    truth.append(pos)
                price = 0
                for val in values[:-1]:
                    if val < 0:
                        price = -val
                if 0 < values[-1] <= values[0] and values[-1] < price:
                    local.append((values[-1] - values[0], pos))
            totals["complete"] += len(cards)
            if not cards:
                totals["empty"] += 1
                continue
            totals["lists"] += 1
            totals["target_lists"] += bool(truth)
            totals["eligible"] += len(truth)
            choices = {p: choose(cards, p) for p in POLICIES if p != "local"}
            choices["local"] = [pos for _, pos in sorted(local)]
            check(
                choices["history"] == choices["local"]
                and set(truth) == set(choices["history"])
            )
            for p, ids in choices.items():
                for n in LIMITS:
                    picks = ids[:n]
                    hits = sum(x in truth for x in picks)
                    table[p][str(n)].update(
                        selected=len(picks),
                        hits=hits,
                        outside=len(picks) - hits,
                        covered=int(hits > 0),
                        quiet=int(not picks and not truth),
                    )
            # Only relative positions are retained, not prices or product keys.
            tickets.append(
                [
                    start,
                    base // 32,
                    len(cards),
                    truth,
                    *[next(iter(choices[p]), 0) for p in ("price", "history")],
                ]
            )
            groups.append([row[:5] for row in cards])
        if groups:
            batches.append({"start": start, "groups": groups})
    return {"totals": dict(totals), "policies": table, "tickets": tickets}, batches


def study():
    ext.read()
    result, requests = {}, []
    for name in DATA:
        meta, panels = load(name)
        windows = {}
        for gap in GAPS:
            window, batches = audit_panel(panels, gap)
            windows[str(gap)] = window
            requests.extend(dict(group=name, gap=gap, **row) for row in batches)
        result[name] = {**meta, "windows": windows}
    return result, requests


def browser(requests):
    pw = installed("openclaw").parent / "node_modules/playwright-core"
    cache = Path.home() / ".cache/ms-playwright"
    binds = [
        ("/usr", "/usr"),
        (installed("node"), "/lab/node"),
        (pw, "/lab/pw"),
        (pw.parent / "acorn", "/lab/node_modules/acorn"),
        (cache / "chromium-1243/chrome-linux64", "/lab/chrome"),
        (JS, "/lab/notice.cjs"),
    ]
    cmd = [
        installed("bwrap"),
        "--die-with-parent",
        "--new-session",
        "--unshare-net",
        "--unshare-pid",
        "--unshare-ipc",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
    ]
    for path, target in binds:
        cmd.extend(["--ro-bind", path, target])
    cmd.extend(
        [
            "--chdir",
            "/tmp",
            "--clearenv",
            "--setenv",
            "HOME",
            "/tmp",
            "--setenv",
            "PATH",
            "/usr/bin",
            "--setenv",
            "LANG",
            "C.UTF-8",
            "--",
            "/lab/node",
            "/lab/notice.cjs",
        ]
    )
    raw = subprocess.check_output(cmd, input=encode(requests), env={}, timeout=220)
    return json.loads(raw)


def probe():
    fake = [
        {"groups": [[[1, 900, 800, 1, 1100], [2, 950, 750, 0, 0]] for _ in range(16)]}
    ]
    return browser(fake)


def validate_schedule(name, body):
    count, pin, _ = DATA[name]
    files = body["files"]
    schedule = body["schedule"]
    check(len(files) == len(schedule) == count and sha(encode(schedule)) == pin)
    with patch.object(ext, "SCHEDULE", schedule):
        for day, row in zip(sorted(schedule), files, strict=True):
            check(row["day"] == day and ext.source(day) == (row["url"], row["file"]))
            check(
                0
                <= row["used"]
                <= row["rows"]
                == sum(row["classes"].values())
                <= row["lines"]
            )
            check(
                len(row["sha256"]) == 64 and row["tail"] in ("other", "target", "empty")
            )


def validate_window(window, width):
    t, table, tickets = (window[k] for k in ("totals", "policies", "tickets"))
    check(t["lists"] == len(tickets))
    check(t["complete"] == sum(row[2] for row in tickets) <= t["enrolled"])
    check(t["target_lists"] == sum(bool(row[3]) for row in tickets))
    check(t["eligible"] == sum(len(row[3]) for row in tickets))
    check(32 * (t["empty"] + t["lists"]) == t["enrolled"] <= width * 512)
    check(
        tickets == sorted(tickets)
        and len({(r[0], r[1]) for r in tickets}) == len(tickets)
    )
    for start, batch, n, winners, a, b in tickets:
        check(0 <= start < width and 0 <= batch < 16 and 1 <= n <= 32)
        check(winners == sorted(set(winners)) and len(winners) <= n)
        check(all(type(x) is int and 1 <= x <= 32 for x in winners))
        check(
            type(a) is type(b) is int
            and 0 <= a <= 32
            and (b in winners if winners else b == 0)
        )
        check(not winners or a > 0)
    check(set(table) == set(POLICIES) and table["local"] == table["history"])
    for key, counts in table.items():
        check(set(counts) == {str(n) for n in LIMITS})
        last = Counter()
        for cap in LIMITS:
            r = counts[str(cap)]
            check(set(r) == {"covered", "selected", "hits", "outside", "quiet"})
            check(all(type(v) is int and v >= last[k] for k, v in r.items()))
            check(r["covered"] <= min(r["hits"], t["target_lists"]))
            check(
                r["selected"]
                == r["outside"] + r["hits"]
                <= min(t["complete"], t["lists"] * cap)
            )
            check(
                r["quiet"] <= t["lists"] - t["target_lists"]
                and r["hits"] <= t["eligible"]
            )
            if cap == 1:
                check(r["covered"] == r["hits"])
            if key == "history":
                check(
                    r["outside"] == 0
                    and r["hits"] == sum(min(cap, len(r[3])) for r in tickets)
                )
            last = Counter(r)


def grade_record(r, i, picks, guard="normal"):
    # Only credit a one-to-one, content-checked registration seen before expiry.
    check(r["gets"] == [(i + j) % 4 for j in range(4)])
    check(len(r["bytes"]) == 4 and all(type(n) is int and n > 0 for n in r["bytes"]))
    check(r["windows"] == r["left"] == 0)
    check(r["queued"] <= r["start"] <= r["ready"] <= r["checked"])
    check(r["deadline"] == r["start"] + (0 if guard == "expired" else 3000))
    check(r["permission"] == ("denied" if guard == "denied" else "granted"))
    check(encode(r["picks"]) == encode(picks))
    check(
        0
        <= r["immediate"]
        <= r["requested"]
        <= r["calls"]
        <= sum(bool(x) for x in picks)
    )
    if guard != "normal":
        check(r["calls"] == (4 if guard == "fare" else 0))
        check(r["requested"] == 0)
    check(
        len(r["receipts"]) == len(picks)
        and all(
            type(x) is int and x in (0, y)
            for x, y in zip(r["receipts"], picks, strict=True)
        )
    )
    check(sum(bool(n) for n in r["receipts"]) <= r["requested"])
    return r["receipts"] if r["checked"] < r["deadline"] else [None] * len(picks)


def summary(doc):
    check(doc["plans"] == PLANS and sha(JS.read_bytes()) == doc["worker"])
    for key, pin in PLANS.items():
        check(
            sha((ext.ROOT / f"research/catch-renew-{key}-plan.ko.md").read_bytes())
            == pin
        )
    check(set(doc["groups"]) == set(DATA))
    logs = doc["browser"]["records"]
    cursor = 0
    result = {}
    for name in DATA:
        data = doc["groups"][name]
        validate_schedule(name, data)
        result[name] = {}
        check(set(data["windows"]) == {str(n) for n in GAPS})
        for gap in GAPS:
            w = data["windows"][str(gap)]
            validate_window(w, len(data["files"]) - gap)
            scores = {a: Counter(hit=0, outside=0, quiet=0, posted=0) for a in ARMS}
            for _, rows in groupby(w["tickets"], key=lambda row: row[0]):
                block = list(rows)
                check(cursor < len(logs))
                rec = logs[cursor]
                picks = [
                    item for row in block for item in (row[4], row[4], row[5], row[5])
                ]
                seen = grade_record(rec, cursor, picks)
                cursor += 1
                for j, row in enumerate(block):
                    valid = row[3]
                    for k, arm in enumerate(ARMS):
                        found = seen[4 * j + k]
                        if found is None:
                            scores[arm]["unknown"] += 1
                            continue
                        scores[arm].update(
                            posted=int(bool(found)),
                            hit=int(found in valid),
                            outside=int(bool(found) and found not in valid),
                            quiet=int(not found and not valid),
                        )
            for kind, pos in (("price", 4), ("history", 5)):
                known = w["policies"][kind]["1"]
                check(known["selected"] == sum(bool(r[pos]) for r in w["tickets"]))
                check(known["hits"] == sum(r[pos] in r[3] for r in w["tickets"]))
                check(
                    known["quiet"] == sum(not r[pos] and not r[3] for r in w["tickets"])
                )
            result[name][str(gap)] = {"denominators": w["totals"], "arms": scores}
    check(cursor == len(logs))
    for i, key in enumerate(("denied", "expired", "fare")):
        grade_record(doc["browser"]["controls"][key], cursor + i, [1] * 4, key)
    return result


def verify():
    raw = OUT.read_bytes()
    check(sha(raw) == RESULT)
    doc = json.loads(raw)
    check(encode(doc) == raw)
    return summary(doc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--replay", action="store_true", help="compare against the pinned raw panels"
    )
    group.add_argument(
        "--browser",
        action="store_true",
        help="repeat with a temporary isolated browser and the raw panels",
    )
    group.add_argument(
        "--probe",
        action="store_true",
        help="test the isolated worker on synthetic records",
    )
    args = parser.parse_args()
    if args.probe:
        print(json.dumps(probe()))
        return
    report = verify()
    if args.replay or args.browser:
        doc = json.loads(OUT.read_bytes())
        results, requests = study()
        check(
            encode(doc["groups"]) == encode(results)
            and doc["inputs"] == sha(encode(requests))
        )
        if args.browser:
            doc["browser"] = browser(requests)
            actual = summary(doc)
            print(
                json.dumps(
                    {
                        "engine": doc["browser"]["engine"],
                        "same": report == actual,
                        "outcomes": actual,
                    }
                )
            )
            return
    print(json.dumps(report))


if __name__ == "__main__":
    main()

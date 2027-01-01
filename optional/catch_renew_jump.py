"""Compare restoring public price evidence from cached editions of Australian catalogues."""

import json
import sys
import zlib
from collections import Counter
from itertools import pairwise
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_fallback as base
from . import catch_renew_jump_wire as wire

ext, sha, encode, check = base.ext, base.sha, base.encode, wire.check
PLAN = base.PLAN.with_name("catch-renew-jump-plan.ko.md")
PLAN_SHA = "d8a24dd688a5841354382259c8f9b9fc4745cfde076a47bc89be6512dc17ee83"
OUT = base.OUT.with_name("catch-renew-jump.json")
PIN = "b00a202a82b29be6e56284857bf7f037b5fe34ce167ccff7913781ef16597c78"
STEPS = (1, 2, 4, 7, 14)
STATUS = (
    "pairs",
    "gaps",
    "complete",
    "renewed",
    "same",
    "changed_hits",
    "changed_outside",
    "lower_hits",
    "lower_outside",
)
SCHEMA = {
    "sizes": wire.KINDS,
    "codecs": wire.CODECS,
    "operations": ["price_edits", "witness_edits", "witness_resets", "patch_bytes"],
    "status": STATUS,
}


def sources():
    check(sha(PLAN.read_bytes()) == PLAN_SHA)
    script = (
        Path(__file__).read_bytes().replace(PIN.encode(), b"")
        if PIN
        else Path(__file__).read_bytes()
    )
    return {
        "plan": PLAN_SHA,
        "script": sha(script),
        "wire": sha(Path(wire.__file__).read_bytes()),
        "parser": sha(Path(ext.__file__).read_bytes()),
        "manifest": ext.INPUT_SHA,
        "fallback": base.RESULT,
        "earlier_blobs": base.BLOBS,
    }


def inputs():
    prior = base.verify()
    manifest, _ = ext.read()
    files = []
    for name, (days, store) in ext.GROUPS.items():
        entries = [ext.plate(day, store) for day in days]
        files.extend(r for _, _, r in entries)
        yield name, [a for a, _, _ in entries]
    check(encode(files) == encode(manifest["files"]))
    schedule = prior["schedule"]
    with patch.object(ext, "DATA", base.RAW), patch.object(ext, "SCHEDULE", schedule):
        check(
            sha(b"".join((base.RAW / ext.source(d)[1]).read_bytes() for d in schedule))
            == base.BLOBS
        )
        entries = [ext.plate(day, 0) for day in schedule]
    check(encode([r for _, _, r in entries]) == encode(prior["files"]))
    yield "earlier", [a for a, _, _ in entries]


def observed(series):
    """Independent backwards check of the most recent normal price for every eligible pair."""
    old, new = series[0], series[-1]
    counts = Counter()
    for i, (left, right) in enumerate(zip(old.values, new.values, strict=True)):
        if left <= 0 or right <= 0:
            continue
        counts["pairs"] += 1
        middle = [p.values[i] for p in series[1:-1]]
        if 0 in middle:
            counts["gaps"] += 1
            continue
        counts["complete"] += 1
        normal = next((-p for p in reversed(middle) if p < 0), 0)
        renewed = right < normal
        plate, cents = new.proof[i]
        check(renewed == (plate > old.tick and cents > right))
        counts["renewed"] += renewed
        counts["same"] += renewed and left == right
        if left != right:
            counts["changed_hits" if renewed else "changed_outside"] += 1
        if left > right:
            counts["lower_hits" if renewed else "lower_outside"] += 1
    return [counts[k] for k in STATUS]


def price_message(kind, start, finish, body):
    data = wire.packet(kind, start, finish, body)
    restored = wire.restore(data, start)
    check(
        restored
        == (finish.values, None if kind.startswith("current") else finish.proof)
    )
    return wire.compressed(data)


def measure(name, panels):
    keys = sorted(panels[0])
    dictionary = encode([name, keys])
    prices = wire.states(panels, keys, wire.tag(dictionary))
    steps = [wire.step(a, b) for a, b in pairwise(prices)]
    snapshots = []
    for target in prices:
        dense = wire.dense(target.values)
        evidence = wire.corrections([wire.EMPTY] * len(keys), target.proof)[0]
        snapshots.append(
            [
                price_message("current_full", prices[0], target, dense),
                price_message("full", prices[0], target, dense + evidence),
            ]
        )
    data = {
        "products": len(keys),
        "plates": len(panels),
        "dictionary": wire.compressed(dictionary),
        "snapshot": snapshots,
        "windows": {},
    }
    for distance in STEPS:
        rows = []
        for end in range(distance, len(prices)):
            start = end - distance
            old, new = prices[start], prices[end]
            bodies, ops = wire.payloads(old, new, steps[start:end])
            sizes = []
            for i, (kind, body) in enumerate(zip(wire.KINDS, bodies, strict=True)):
                sizes.append(
                    snapshots[end][i // 2]
                    if i in (0, 2)
                    else price_message(kind, old, new, body)
                )
            rows.append(
                {
                    "from": old.tick,
                    "to": new.tick,
                    "operations": ops,
                    "status": observed(prices[start : end + 1]),
                    "sizes": sizes,
                }
            )
        data["windows"][str(distance)] = rows
        print(name, distance, len(rows), file=sys.stderr, flush=True)
    data["summary"] = summarize(data)
    return data


def sums(rows, key, fields):
    return {field: sum(r[key][i] for r in rows) for i, field in enumerate(fields)}


def costs(series, rows, c):
    counts = Counter()
    for row in rows:
        a, b, f, r, d, h = [col[c] for col in row["sizes"]]
        compact = min(d, h)
        current = min(a, b)
        prior = min(f, r)
        best = min(compact, prior)
        dictionary = series["dictionary"][c]
        first = series["snapshot"][row["from"] - 1]
        setup = dictionary + first[1][c]
        counts.update(
            {
                "current_full": a,
                "current_diff": b,
                "current": current,
                "full": f,
                "replay": r,
                "jump_diff": d,
                "jump_dense": h,
                "jump": compact,
                "previous": prior,
                "best": best,
                "setup": setup,
                "cold_current": dictionary + first[0][c] + current,
                "cold_previous": setup + prior,
                "cold_best": setup + best,
                "previous_plus_512": prior + 512,
                "best_plus_512": best + 512,
                "ten_full": int(f >= 10 * best),
                "hundred_full": int(f >= 100 * best),
                "ten_prior": int(prior >= 10 * best),
                "hundred_prior": int(prior >= 100 * best),
                "jump_better": int(compact < prior),
                "jump_worse": int(compact > prior),
            }
        )
    return dict(counts)


def valid_sizes(sizes):
    check(len(sizes) == 3 and all(type(n) is int and n > 0 for n in sizes))


def summarize(data):
    results = {}
    n = data["plates"]
    check(n in (6, 22, 36) and data["products"] > 0 and len(data["snapshot"]) == n)
    valid_sizes(data["dictionary"])
    for full in data["snapshot"]:
        check(len(full) == 2)
        for col in full:
            valid_sizes(col)
    check(set(data["windows"]) == {str(k) for k in STEPS})
    for distance in STEPS:
        rows = data["windows"][str(distance)]
        check(len(rows) == max(n - distance, 0))
        for i, row in enumerate(rows, 1):
            check(row["from"] == i and row["to"] == i + distance)
            check(len(row["operations"]) == 4 and len(row["status"]) == len(STATUS))
            check(
                all(
                    type(v) is int and v >= 0 for v in row["status"] + row["operations"]
                )
            )
            changed, edits, removed, patch_bytes = row["operations"]
            check(changed <= data["products"] and removed <= edits <= data["products"])
            check((edits == 0) == (patch_bytes == 0) and (distance != 1 or edits == 0))
            pairs, gap, complete, renewed, same, hit, false, fall, wrong = row["status"]
            check(pairs == gap + complete and pairs <= data["products"])
            check(
                complete >= renewed == same + hit
                and hit >= fall
                and complete - renewed >= false >= wrong
            )
            check(renewed <= edits)
            check(len(row["sizes"]) == len(wire.KINDS))
            for size in row["sizes"]:
                valid_sizes(size)
            a, b, f, r, d, h = row["sizes"]
            check([a, f] == data["snapshot"][i + distance - 1])
            check(d[0] == b[0] + patch_bytes and h[0] == a[0] + patch_bytes)
            if distance == 1:
                check(r[0] == 1 + min(a[0], b[0]))
        results[str(distance)] = {
            "windows": len(rows),
            "operations": sums(rows, "operations", SCHEMA["operations"]),
            "status": sums(rows, "status", STATUS),
            "bytes": {
                codec: costs(data, rows, c) for c, codec in enumerate(wire.CODECS)
            }
            if rows
            else {},
        }
    return results


def validate(record):
    check(record["sources"] == sources() and encode(record["schema"]) == encode(SCHEMA))
    check(record["groups"].keys() == {*ext.GROUPS, "earlier"})
    for name, group in record["groups"].items():
        check(
            group["plates"] == (36 if name == "earlier" else len(ext.GROUPS[name][0]))
        )
        check(encode(group["summary"]) == encode(summarize(group)))
    return record


def replay():
    enc, dec = wire.libs()
    return validate(
        {
            "sources": sources(),
            "schema": SCHEMA,
            "versions": {
                "brotli": enc.BrotliEncoderVersion(),
                "decoder": dec.BrotliDecoderVersion(),
                "zlib": zlib.ZLIB_RUNTIME_VERSION,
            },
            "groups": {name: measure(name, panels) for name, panels in inputs()},
        }
    )


def verify():
    raw = OUT.read_bytes()
    check(sha(raw) == PIN)
    return validate(json.loads(raw))


if __name__ == "__main__":
    if sys.argv[1:] == ["--measure"] and not PIN:
        raw = encode(replay())
        with OUT.open("xb") as out:
            out.write(raw)
        print(sha(raw))
    elif sys.argv[1:] in ([], ["--replay"]):
        result = verify()
        if len(sys.argv) > 1:
            check(encode(result) == encode(replay()))
        for name, series in result["groups"].items():
            print(name, series["summary"]["7"])
    else:
        raise ValueError("Use --replay to verify all 86 source files")

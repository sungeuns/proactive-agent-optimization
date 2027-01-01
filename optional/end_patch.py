"""Measure bytes for each complete branch-level answer, without publishing any retailer row."""

import argparse
import json
from collections import Counter
from datetime import date
from pathlib import Path

from tools.end_exchange import publish, review
from tools.end_patch import MODES, apply, encode, require, size, variants

from . import change_history as history

OUT = history.OUT.with_name("end-patch.json")


def convert(source, branch, day):
    return [
        branch,
        str(day),
        [
            [int(n), str(row.start), str(row.end), row.terms.hex()]
            for (b, n), row in source.items()
            if b == branch
        ],
    ]


def panel(days, pairs):
    total = Counter()
    samples = []
    for left, right in pairs:
        previous = days[left]
        latest = days[right]
        for branch in sorted({k[0] for k in previous}):
            rows = []
            for (store, id_), old in previous.items():
                if branch != store or not old.start <= left < right < old.end:
                    continue
                new = latest.get((store, id_))
                link = history.reason(old, new)
                valid = link in ("shorter", "longer", "same")
                end = new.end.toordinal() if valid else None
                if not valid:
                    total["recheck"] += 1
                else:
                    total["paired"] += 1
                    was = history.enough(old.end, right, 7)
                    now = history.enough(new.end, right, 7)
                    total["gained"] += now and not was
                    total["lost"] += was and not now
                rows.append(
                    (
                        [
                            int(id_),
                            old.start.toordinal(),
                            old.end.toordinal(),
                            old.terms.hex(),
                        ],
                        end,
                    )
                )
            rows.sort()
            data = [a for a, _ in rows]
            answer = [b for _, b in rows]
            base = branch, left.toordinal(), right.toordinal(), data
            options = variants(*base, answer)
            counts = {}
            for name, packet in options.items():
                restored = apply(*base, json.loads(encode(packet)))
                require(restored == answer)
                counts[name] = size(packet)
            counts["keyed_best"] = min(counts[k] for k in ("all", "changed", "gaps"))
            counts["best"] = min(counts.values())
            # Exercise the public JSON exchange independently, including same-day rows.
            prior = convert(previous, branch, left)
            current = convert(latest, branch, right)
            packet = publish(prior, current)
            actual = review(prior, json.loads(encode(packet)), right.toordinal(), 7)
            require(size(packet) == counts["best"] and actual["compared"] == len(rows))
            returned = {key: day for key, _, day in actual["changes"]}
            expected = {
                row[0]: str(date.fromordinal(end)) if end is not None else None
                for row, end in rows
                if end != row[2]
            }
            require(returned == expected)
            total.update(counts)
            total["base_gzip"] += size(data)
            total["answers"] += 1
            total["rows"] += len(data)
            samples.append(counts)
    return {"total": dict(total), "sizes": samples}


def build(folder):
    days, sets = history.load_snapshots(folder)
    return {k: panel(days, pairs) for k, pairs in history.panels(sets).items()}


def validate(analysis):
    reference = json.loads(history.OUT.read_bytes())
    for k, expected in (("main", 126), ("offset", 28)):
        group = analysis[k]
        total = group["total"]
        require(len(group["sizes"]) == total["answers"] == expected)
        changes = reference[k]["before_whole_days"]["7d_exclude"]
        require(all(total[key] == changes[key] for key in ("lost", "gained")))
        require(sum(changes.values()) == total["paired"])
        require(
            total["rows"]
            == total["paired"] + total["recheck"]
            == sum(reference[k]["by_old_end"]["before"].values())
        )
        sizes = Counter()
        for row in group["sizes"]:
            require(
                row["keyed_best"] == min(row[m] for m in ("all", "changed", "gaps"))
            )
            require(row["best"] == min(row[m] for m in MODES))
            sizes.update(row)
        require(all(v == total[m] for m, v in sizes.items()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?")
    root = parser.parse_args().folder
    result = build(root) if root else json.loads(OUT.read_bytes())
    validate(result)
    if root:
        OUT.write_text(json.dumps(result, indent=2) + "\n")
    for group in result.values():
        print(group["total"])

"""Prepare blinded, synthetic WooCommerce exercises offline. Never contact a store."""

import argparse
import csv
import random
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tools.woo_dates import HEADER

IMPORT = ("SKU", "Name", "Published", "Regular price", "Sale price", *HEADER[1:])
KEY = (
    "SKU",
    "planned_start",
    "planned_end",
    "seeded_start",
    "seeded_end",
    "cause",
    "disjoint",
)
ASSIGNMENTS = ("team", "campaign", "method", "sequence", "batch")


def assignments(seed):
    rng = random.Random(seed + "/allocation")
    usual_first = rng.sample("ABCDE", 3)
    codes = iter(rng.sample(range(16**12), 15))
    for team in "ABCDE":
        methods = ("usual", "plugin")
        if team not in usual_first:
            methods = methods[::-1]
        for order, method in enumerate(methods, 1):
            yield team, 1, method, order, f"{next(codes):012x}"
        # The second method is a choice, never an assignment.
        yield team, 2, "", "", f"{next(codes):012x}"


def scenarios(width):
    # WooCommerce includes the final second. Shifting by width touches it,
    # shifting by width + 1 misses it. Every plan spans 2–8 hours.
    moves = (-9 * 3600, -3600, -900, -1, 900, 3600, width, width + 1)
    offsets = (-3600, -900, 900, 3600)
    return (
        [("match", 0, 0)] * 80
        + [("shifted", d, d) for d in moves]
        + [("start_only", d, 0) for d in offsets]
        + [("end_only", 0, d) for d in offsets]
        + [("both", -900, 3600), ("both", 900, -3600)]
        + [("missing", None, None)] * 2
    )


def batch(seed, campaign, code):
    # Separate the visible identifiers and schedules from the hidden permutation.
    visible = random.Random(f"{seed}/{code}/plan")
    hidden = random.Random(f"{seed}/{code}/issues")
    anchor = datetime(2032, 4 + campaign, 2, tzinfo=timezone.utc)
    plan, drafts, key = [], [], []
    ids = visible.sample(range(16**8), 100)
    for sku_id, index in zip(ids, hidden.sample(range(100), 100), strict=True):
        sku = f"OW-{code.upper()}-{sku_id:08X}"
        start = anchor + timedelta(minutes=15 * visible.randrange(7 * 96))
        width = visible.randint(8, 32) * 900
        end = start + timedelta(seconds=width)
        row = (sku, stamp(start), stamp(end))
        plan.append(row)
        cause, left, right = scenarios(width)[index]
        if cause == "missing":
            key.append((*row, "", "", cause, ""))
            continue
        first = start + timedelta(seconds=left)
        last = end + timedelta(seconds=right)
        dates = (stamp(first), stamp(last))
        disjoint = int(first > end or last < start)
        key.append((*row, *dates, cause, disjoint))
        # Same draft fields as the throwaway importer in optional/woo/dates.php.
        drafts.append((sku, sku, -1, 900000, 700000, *dates))
    hidden.shuffle(drafts)
    return plan, drafts, key


def stamp(value):
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def write_csv(path, header, rows):
    with path.open("x", encoding="utf-8", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def generate(root, seed=None):
    if seed is None:
        seed = secrets.token_hex(32)
    if not re.fullmatch("[0-9a-f]{64}", seed):
        raise ValueError("Invalid seed")
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    private = root / "private"
    private.mkdir(mode=0o700)
    with (private / "seed.txt").open("x", encoding="ascii", newline="\n") as out:
        out.write(seed + "\n")
    allocation = list(assignments(seed))
    for _, campaign, _, _, code in allocation:
        packet = root / "merchant" / code
        operator = private / code
        packet.mkdir(parents=True)
        operator.mkdir(mode=0o700)
        plan, drafts, key = batch(seed, campaign, code)
        write_csv(packet / "plan.csv", HEADER, plan)
        write_csv(operator / "import.csv", IMPORT, drafts)
        write_csv(operator / "key.csv", KEY, key)
    # Write the assignment sheet only after every batch is complete.
    write_csv(private / "assignments.csv", ASSIGNMENTS, allocation)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("output", type=Path, help="new, private local directory")
    parser.add_argument("--seed-file", type=Path, help="replay a private seed.txt")
    args = parser.parse_args()
    try:
        seed = None
        if args.seed_file:
            with args.seed_file.open("rb") as source:
                seed = source.read(66).decode("ascii").removesuffix("\n")
        generate(args.output, seed)
    except FileExistsError:
        parser.error(
            "Choose a new output directory. Existing files are never replaced."
        )
    except (ValueError, OSError):
        parser.error(
            "Check the private seed file and output permissions. Discard partial runs."
        )
    print(
        "Synthetic exercises only. 15 batches ready. Share only the assigned plan.csv."
    )


if __name__ == "__main__":
    main()

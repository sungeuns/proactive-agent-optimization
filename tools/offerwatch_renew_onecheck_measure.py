"""Local counterfactual for one watch and one alert per seller event."""

import argparse
import csv
import io
import json
import re
from collections import defaultdict
from pathlib import Path

HEADER = ["revision", "event", "accept", "reject", "unknown"]
LIMIT = 16 * 1024 * 1024


def need(ok):
    if not ok:
        raise ValueError("입력 파일의 형식과 합계를 확인하세요.")


def count(value):
    need(re.fullmatch(r"(?:0|[1-9][0-9]{0,5})", value))
    return int(value)


def calculate(raw):
    need(type(raw) is bytes and len(raw) <= LIMIT and b"\x00" not in raw)
    reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    need(next(reader, None) == HEADER)
    groups = defaultdict(list)
    previous = 0
    for row in reader:
        need(len(row) == 5)
        revision, code, *amounts = row
        order = count(revision)
        need(previous < order and re.fullmatch("[A-Za-z0-9][A-Za-z0-9._-]{0,63}", code))
        previous = order
        accepted, rejected, unknown = map(count, amounts)
        need(0 < accepted + rejected + unknown <= 999999)
        groups[code].append((accepted, rejected, unknown))
    need(groups)
    before = by_version = by_event = held = revisions = has_yes = saved_largest = 0
    for rounds in groups.values():
        total = sum(sum(row) for row in rounds)
        before += total
        revisions += len(rounds)
        # Disagreement and partial traces never count toward potential savings.
        if any(u or (a and r) for a, r, u in rounds):
            held += 1
            by_version += total
            by_event += total
            continue
        by_version += len(rounds)
        first = next((i for i, (a, _, _) in enumerate(rounds, 1) if a), None)
        has_yes += int(first is not None)
        work = first or len(rounds)
        by_event += work
        saved_largest = max(saved_largest, total - work)
    return {
        "events": len(groups),
        "revisions": revisions,
        "unresolvedEvents": held,
        "consistentEventsWithApproval": has_yes,
        "checks": before,
        "ifOnePerRevision": by_version,
        "ifOnePerApprovedEvent": by_event,
        "maxSavedBySingleEvent": saved_largest,
        "tenfoldVsIndependent": before >= 10 * by_event,
        "tenfoldVsRevision": by_version >= 10 * by_event,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("csv", type=Path)
    args = p.parse_args()
    try:
        need(args.csv.is_file() and not args.csv.is_symlink())
        with args.csv.open("rb") as f:
            result = calculate(f.read(LIMIT + 1))
    except (OSError, ValueError, csv.Error):
        p.error("CSV 형식, 판 순서, 코드와 집계 수를 확인하세요.")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

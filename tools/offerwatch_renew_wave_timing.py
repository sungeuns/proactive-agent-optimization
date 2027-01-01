"""Test a burst waiting budget against paired seller measurements. Offline only."""

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

HEADER = "count,trial,individual_us,first_us,group_us"
LIMIT = 262144
ERROR = "같은 상품 수별로 두 번 이상 측정한 양의 정수 시간표를 확인하세요."


def need(ok):
    if not ok:
        raise ValueError(ERROR)


def project(raw, wait_ms=0, target=10):
    need(
        type(wait_ms) is int
        and 0 <= wait_ms <= 3600000
        and type(target) is int
        and 1 <= target <= 1000
    )
    need(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    text = (
        raw.decode("utf-8-sig")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .removesuffix("\n")
    )
    header, *rows = text.split("\n")
    need(header == HEADER and 2 <= len(rows) <= 4096)
    groups = defaultdict(dict)
    for r in rows:
        cells = r.split(",")
        need(len(cells) == 5 and all(re.fullmatch("[1-9][0-9]{0,9}", v) for v in cells))
        n, trial, individual, first, group = map(int, cells)
        need(
            n <= 128
            and trial not in groups[n]
            and first <= individual
            and (n != 1 or first == individual)
        )
        groups[n][trial] = (individual, first, group)
    out = []
    for n in sorted(groups):
        observations = groups[n].values()
        need(len(observations) >= 2)
        waits = [individual // target - group for individual, _, group in observations]
        difference = [
            group + wait_ms * 1000 - first for _, first, group in observations
        ]
        speed = min(
            individual / (group + wait_ms * 1000)
            for individual, _, group in observations
        )
        out.append(
            {
                "count": n,
                "trials": len(waits),
                "minRatio": round(speed, 3),
                "targetInEveryTrial": min(waits) >= wait_ms * 1000,
                "maxWaitUs": max(-1, min(waits)),
                "worstFirstDelayUs": max(difference),
            }
        )
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("csv", type=Path)
    p.add_argument("--wait-ms", type=int, default=0)
    p.add_argument("--target", type=int, default=10)
    a = p.parse_args()
    try:
        with a.csv.open("rb") as f:
            result = project(f.read(LIMIT + 1), a.wait_ms, a.target)
        print(json.dumps(result, indent=2))
    except (ValueError, OSError):
        p.error(ERROR)


if __name__ == "__main__":
    main()

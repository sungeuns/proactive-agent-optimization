"""Offline upper-bound experiment on public read logs, with no customer identifiers."""

import argparse
import json
import re
import sys

HEADER = "at_ms,group,edition,base,read_ms,origin_bytes,client_bytes,budget_ms"
LIMIT = 8 * 1024 * 1024
CODE = re.compile("[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def number(raw, zero=False):
    if not re.fullmatch("0|[1-9][0-9]{0,14}", raw) or (not zero and raw == "0"):
        raise ValueError
    return int(raw)


def parse(raw):
    if not isinstance(raw, bytes) or len(raw) > LIMIT:
        raise ValueError
    lines = raw.decode("ascii").replace("\r\n", "\n").removesuffix("\n").split("\n")
    if not 2 <= len(lines) <= 65537 or lines[0] != HEADER:
        raise ValueError
    previous = -1
    editions = {}
    rows = []
    for line in lines[1:]:
        t, key, rev, base, latency, origin, client, budget = line.split(",")
        at = number(t, True)
        version = number(rev)
        prior = number(base, True)
        if (
            not CODE.fullmatch(key)
            or at < previous
            or version < editions.get(key, 1)
            or prior > version
        ):
            raise ValueError
        previous = at
        editions[key] = version
        rows.append(
            (
                at,
                key,
                version,
                prior,
                number(latency),
                number(origin),
                number(client),
                number(budget),
            )
        )
    return rows


def estimate(rows, policy, overhead):
    deadlines = {}
    previous = {}
    for t, key, rev, *_ in rows:
        if key in previous and previous[key] != rev:
            deadlines[key, previous[key]] = t
        previous[key] = rev
    active = {}
    first = final = origin_bytes = client_bytes = timely = held = valid = 0
    for t, key, rev, base, duration, origin, client, budget in rows:
        part = (key, rev, base if policy == "byBase" else 0)
        until = active.get(part, 0)
        if policy == "alone" or until <= t:
            if base:
                final += 1
            else:
                first += 1
            origin_bytes += origin
            until = t + duration
            active[part] = until
        client_bytes += client
        ready = until - t < budget
        changed = until >= deadlines.get((key, rev), float("inf"))
        timely += int(ready)
        held += int(changed)
        valid += int(ready and not changed)
    fixed = 0 if policy == "alone" else overhead
    return {
        "reads": first + final,
        "newReadsForRegistration": first,
        "newReadsForRefresh": final,
        "originBytes": origin_bytes,
        "deviceBytes": client_bytes,
        "extraBytes": fixed,
        "bothBytes": origin_bytes + client_bytes + fixed,
        "inBudget": timely,
        "changedDuringRead": held,
        "currentInBudget": valid,
    }


def analyze(raw, overhead=0):
    if type(overhead) is not int or not 0 <= overhead < 10**15:
        raise ValueError
    rows = parse(raw)
    cases = {
        kind: estimate(rows, kind, overhead) for kind in ("alone", "byBase", "byGroup")
    }
    return {
        "observations": len(rows),
        "models": cases,
        "maxExtraBytesForTie": cases["alone"]["originBytes"]
        - cases["byGroup"]["originBytes"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extra-bytes", type=int, default=0)
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                analyze(sys.stdin.buffer.read(LIMIT + 1), args.extra_bytes), indent=2
            )
        )
    except ValueError:
        parser.error(
            "공개 묶음 코드, 판 순서, 양의 비용, 파일 크기와 열 순서를 확인하세요."
        )


if __name__ == "__main__":
    main()

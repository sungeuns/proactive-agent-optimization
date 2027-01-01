"""Analyze paired local observations, omitting even pseudonymous case IDs from output."""

import itertools
import json
import re
import sys
from statistics import median

LIMIT = 1048576
HEADER = "case_id,method,eligible,deadline_ms,published_ms,received_ms,checked_ms,callback_ms,visible_ms,visible_for_ms,accurate,displays"
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}")
NUM = re.compile(r"0|[1-9][0-9]{0,9}")
STAGES = ("publish", "receive", "check", "callback", "visible")
MINIMUM = 500


def need(ok):
    if not ok:
        raise ValueError("invalid timing observations")


def parse(line):
    values = line.split(",")
    need(len(values) == 12)
    for i, s in enumerate(values):
        if s.startswith('"') and s.endswith('"') and len(s) >= 2:
            values[i] = s[1:-1]
    return values


def number(x):
    if not x:
        return None
    need(NUM.fullmatch(x) and int(x) <= 2147483647)
    return int(x)


def dataset(raw):
    need(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    text = raw.decode("utf-8-sig").replace("\r\n", "\n")
    lines = text.removesuffix("\n").split("\n")
    need(1 < len(lines) <= 10001 and parse(lines[0]) == HEADER.split(","))
    cases = {}
    methods = set()
    for line in lines[1:]:
        key, method, *fields = parse(line)
        need(ID.fullmatch(key) and ID.fullmatch(method))
        truth, deadline, *times, duration, correct, displays = map(number, fields)
        need(truth in (0, 1) and deadline and (displays is None or displays <= 10000))
        known = [t for t in times if t is not None]
        need(sorted(known) == known)
        if displays:
            need(times[-1] is not None and duration and correct in (0, 1))
        else:
            need(duration is correct is times[-1] is None)
        flag, limit, values = cases.setdefault(key, (truth, deadline, {}))
        need((flag, limit) == (truth, deadline) and method not in values)
        methods.add(method)
        need(len(methods) <= 8)
        values[method] = (times, duration, correct, displays)
    return cases, sorted(methods)


def score(samples, method):
    due = hits = wrong = late = short = duplicates = 0
    stages = {name: [] for name in STAGES}
    valid = set()
    for i, (eligible, deadline, values) in enumerate(samples):
        times, duration, correct, count = values[method]
        for name, (a, b) in zip(STAGES, itertools.pairwise([0, *times]), strict=True):
            if a is not None and b is not None:
                stages[name].append(b - a)
        due += eligible
        if not count:
            continue
        delayed = times[-1] + MINIMUM > deadline
        brief = duration < MINIMUM
        wrong += int(not eligible or not correct)
        late += int(delayed)
        short += int(brief)
        duplicates += count - 1
        if eligible and correct and not (brief or delayed):
            hits += 1
            valid.add(i)
    return {
        "eligible": due,
        "hits": hits,
        "missed": due - hits,
        "false": wrong,
        "late": late,
        "short": short,
        "duplicates": duplicates,
        "stageMs": {
            k: {"n": len(v), "median": median(v) if v else None}
            for k, v in stages.items()
        },
    }, valid


def summarize(raw):
    cases, methods = dataset(raw)
    samples = [
        row
        for row in cases.values()
        if len(row[2]) == len(methods)
        and all(item[-1] is not None for item in row[2].values())
    ]
    results = {}
    valid = {}
    for method in methods:
        values, hits = score(samples, method)
        present = [row[2][method] for row in cases.values() if method in row[2]]
        results[method] = {
            **values,
            "missingRows": len(cases) - len(present),
            "unobserved": sum(item[-1] is None for item in present),
        }
        valid[method] = hits
    return {
        "cases": len(cases),
        "comparable": len(samples),
        "excluded": len(cases) - len(samples),
        "methods": results,
        "pairs": [
            {
                "left": a,
                "right": b,
                "leftOnly": len(valid[a] - valid[b]),
                "rightOnly": len(valid[b] - valid[a]),
                "both": len(valid[a] & valid[b]),
            }
            for a, b in itertools.combinations(methods, 2)
        ],
    }


if __name__ == "__main__":
    try:
        print(json.dumps(summarize(sys.stdin.buffer.read(LIMIT + 1)), indent=2))
    except ValueError:
        sys.exit("열 이름, 관측값, 중복 및 시간 순서를 확인하세요.")

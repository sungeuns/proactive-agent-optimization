"""Choose fixed receipt timers from a past period and audit a later period."""

import io
import re
from collections import Counter
from itertools import product

from tools.offerwatch_catch import need, number
from tools.offerwatch_catch_fit import LIMIT, LedgerError

CAPS = (10, 11, 15, 20, 21, 30)
OFF = 4


def band(ms, deadline):
    """Round a measured duration up to a quarter. 5 denotes no timely receipt."""
    if ms == "-":
        return "5"
    need(re.fullmatch("[1-9][0-9]{0,8}", ms))
    return str(min(5, (4 * int(ms) + deadline - 1) // deadline))


def from_csv(raw, deadline):
    number(deadline, 1, 86_400_000)
    need(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    rows = io.StringIO(raw.decode("utf-8-sig"), newline=None)
    columns = next(rows, "").removesuffix("\n").split(",")
    if columns not in (["split", "a_ms", "b_ms"], ["split", "a_ms", "b_ms", "c_ms"]):
        raise LedgerError(
            "CSV 1행에 split,a_ms,b_ms 또는 split,a_ms,b_ms,c_ms를 입력하세요."
        )
    periods = {"train": Counter(), "test": Counter()}
    for i, row in enumerate(rows, 2):
        try:
            need(i <= 100001 and len(row) <= 48)
            split, *values = row.removesuffix("\n").split(",")
            need(len(values) == len(columns) - 1)
            need(split == "test" or (split == "train" and not periods["test"]))
            key = "".join(band(v, deadline) for v in values)
            periods[split][key] += 1
        except ValueError:
            raise LedgerError(
                f"CSV {i}행의 기간과 회신 시간을 확인하세요. 실패는 - 로 표시하세요."
            ) from None
    if not all(periods.values()):
        raise LedgerError("앞 기간 train과 뒤 기간 test를 모두 넣으세요.")
    return assess(**periods) | {"deadline_ms": deadline, "sent": False}


def score(histogram, schedule):
    """Launch any due attempts unless an earlier one already completed."""
    attempts = misses = 0
    ordered = sorted((when, i) for i, when in enumerate(schedule) if when != OFF)
    for key, count in histogram.items():
        finish = 5
        for when, i in ordered:
            if when >= finish:
                break
            attempts += count
            finish = min(finish, when + int(key[i]))
        misses += count * (finish > 4)
    return misses, attempts


def feasible(channels):
    return (x for x in product(range(5), repeat=channels) if 0 in x)


def choose(train):
    channels = len(next(iter(train)))
    n = sum(train.values())
    models = sorted((*score(train, times), times) for times in feasible(channels))

    def first(matches):
        return next(row for row in models if matches(row[1], row[2]))

    result = {}
    for k in range(1, channels + 1):
        result[f"parallel_{k}"] = first(
            lambda _, t, k=k: t.count(0) == k and set(t) <= {0, OFF}
        )
    for c in CAPS:
        if c <= 10 * channels:
            result[f"limit_{c}"] = first(
                lambda attempts, _, c=c: 10 * attempts <= c * n
            )
    return result


def assess(train, test):
    """The evaluation set is never used to choose a schedule."""
    need(train and test)
    size = len(next(iter(train)))
    need(size in (2, 3))
    for hist in (train, test):
        need(
            all(
                len(s) == size and set(s) <= set("12345") and type(n) is int and n > 0
                for s, n in hist.items()
            )
        )
    selected = choose(train)
    n = sum(test.values())
    reports = {}
    floor = test.get("5" * size, 0)
    for name, (past, cost, schedule) in selected.items():
        missed, sent = score(test, schedule)
        need(floor <= missed <= n <= sent <= size * n)
        reports[name] = {
            "start_quarters": [None if t == OFF else t for t in schedule],
            "train_misses": past,
            "train_attempts": cost,
            "test_misses": missed,
            "test_attempts": sent,
        }
    for key, report in reports.items():
        if not key.startswith("limit_"):
            continue
        cap = int(key.split("_")[1])
        ok = 10 * report["test_attempts"] <= cap * n
        report["within_budget"] = ok
        report["passed"] = {}
        for base in ("parallel_1", "parallel_2"):
            ref = reports[base]["test_misses"]
            report["passed"][base] = [
                k
                for k in (10, 100)
                if ok and ref > 0 and k * report["test_misses"] <= ref
            ]
    return {
        "train": sum(train.values()),
        "test": n,
        "common_misses": floor,
        "policies": reports,
    }

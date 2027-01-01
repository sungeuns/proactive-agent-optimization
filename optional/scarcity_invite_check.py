"""Offline check of the recorded five-second invitations and one prior batch replay."""

import argparse
import json
from collections import Counter

from optional import scarcity_check as base
from optional.scarcity_check import same, stamp
from tools.sale_times import require

FILE = base.REPORT.with_name("scarcity-invite.json")
POSITIONS = (1, 3, 8, 9, 31)
PLANS = {"three": [3] * 33 + [1], "sweep": [2, 6, 92], "short": [1, 2, 4]}
END = 5000


def read():
    raw = FILE.read_bytes()
    source = json.loads(raw)
    require(raw == json.dumps(source, separators=(",", ":")).encode() + b"\n")
    return source


def costs(rows, start=0):
    calls = [c for row in rows for c in row["calls"]]
    return {
        "carts": len(rows),
        "started": sum(r["calls"][0][1] < start + END for r in rows),
        "completed": sum(r["calls"][-1][2] < start + END for r in rows),
        "rest": len(calls),
        "request": sum(c[4] for c in calls),
        "body": sum(c[5] for c in calls),
    }


def replay(source):
    base.verify(source)
    batch = source["waves"][0]["fresh"]
    start = batch["begin"]
    times = [row["calls"][-1][2] - start for row in batch["rows"]]
    cases = []
    for first in POSITIONS:
        eligible = [(t, i) for i, t in enumerate(times, 1) if i >= first and t < END]
        cases.append(
            {
                "first": first,
                "own_ms": times[first - 1],
                "eligible": len(eligible),
                "earliest": list(reversed(min(eligible))) if eligible else None,
            }
        )
    return {
        **costs(batch["rows"], start),
        "elapsed": batch["done"] - start,
        "cases": cases,
    }


def attempt(record, first, mode):
    require(set(record) == {"first", "mode", "waves", "winner", "status"})
    same([record["first"], record["mode"]], [first, mode])
    plan = PLANS[mode]
    states = Counter()
    rows = []
    done = allocated = 0
    win = None
    waves = record["waves"]
    for wave, size in zip(waves, plan[: len(waves)], strict=True):
        require(set(wave) == {"allocated", "chunks"} and wave["chunks"])
        same(wave["allocated"], size)
        allocated += size
        for batch in wave["chunks"]:
            require(win is None and done < END and len(rows) < allocated)
            n = min(3, allocated - len(rows))
            base.verify_batch(batch, 1, False, n, True, done, 3)
            done = batch["done"]
            require(batch["begin"] < END)
            for row in batch["rows"]:
                rows.append(row)
                if done >= END:
                    continue
                if len(rows) < first:
                    states["passed"] += 1
                elif win is not None:
                    states["full"] += 1
                else:
                    win = len(rows)
                    states["issued"] += 1
        if done >= END:
            states["expired"] += allocated - sum(states.values())
        elif win:
            states["passed"] += allocated - len(rows)
        else:
            require(len(rows) == allocated)
    require(win or done >= END or len(waves) == len(plan))
    winner = record["winner"]
    if win:
        require(type(winner) is list and len(winner) == 2)
        same(winner[0], win)
        stamp(winner[1], done, END - 1)
    else:
        same(winner, None)
    schedule = {"parallel": 3} if mode == "three" else {"sizes": plan}
    same(
        record["status"],
        {"turn": len(waves), "end": 5, "limit": 1, **schedule, "states": +states},
    )
    return {
        "first": first,
        "mode": mode,
        "winner": winner,
        "allocated": allocated,
        "done": done,
        **costs(rows),
    }


def verify(source, prior):
    baseline = replay(prior)
    require(set(source) == {"versions", "before", "after", "attempts", "opened"})
    same(source["versions"], prior["versions"])
    epoch = 0
    for key in ("before", "after"):
        epoch = stamp(source[key]["at"], epoch or 1)
        same(source[key], {**prior["waves"][0]["before"]["inventory"], "at": epoch})
    modes = list(PLANS)
    schedule = [
        (first, m)
        for j, first in enumerate(POSITIONS)
        for m in modes[j % 3 :] + modes[: j % 3]
    ]
    results = [
        attempt(a, f, m) for a, (f, m) in zip(source["attempts"], schedule, strict=True)
    ]
    same(source["opened"], sum(r["carts"] for r in results))
    require(
        sum(max(r["done"], (r["winner"] or [0, 0])[1]) for r in results)
        < 1000 * (epoch - source["before"]["at"] + 1)
    )
    return {"baseline": baseline, "attempts": results}


def summary(report):
    b = report["baseline"]
    print("기존 한 묶음 재생, 5초 미만 시작·완료, 전체 실행 비용 (JSON 본문 B)")
    print(
        f"{b['started']} 시작 / {b['completed']} 완료 / {b['carts']}개 {b['elapsed']}ms REST {b['rest']} 송신 {b['request']} 수신 {b['body']}"
    )
    for c in b["cases"]:
        print(
            f"#{c['first']} 본인 {c['own_ms']}ms 기한 내 적격 {c['eligible']} 최속 [번호, ms] {c['earliest']} (발급 미측정)"
        )
    if "attempts" not in report:
        return
    print("조건 방식 배정 카트 시작 완료 첫발급[번호,ms] 마지막묶음ms REST 송신B 수신B")
    for mode in PLANS:
        group = [r for r in report["attempts"] if r["mode"] == mode]
        for r in group:
            print(
                *(
                    r[k]
                    for k in [
                        "first",
                        "mode",
                        "allocated",
                        "carts",
                        "started",
                        "completed",
                        "winner",
                        "done",
                        "rest",
                        "request",
                        "body",
                    ]
                )
            )
        print(
            mode,
            "합계 발급",
            sum(bool(r["winner"]) for r in group),
            "/5",
            *(
                f"{k}={sum(r[k] for r in group)}"
                for k in ("carts", "rest", "request", "body")
            ),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay", action="store_true", help="only check the prior 100 guests"
    )
    if parser.parse_args().replay:
        summary({"baseline": replay(base.read())})
    else:
        summary(verify(read(), base.read()))

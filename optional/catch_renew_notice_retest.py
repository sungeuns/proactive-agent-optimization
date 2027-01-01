"""Separate exploratory browser repeat with the post-gap observations."""

import json
import sys

from . import catch_renew_notice_gaps as audit

n = audit.n
check = n.check
OUT = n.OUT.with_name("catch-renew-notice-retest.json")
PLAN = n.ext.ROOT / "research/catch-renew-notice-retest-plan.ko.md"
PIN = "22a947efce08c2b4b3b15749bc54edcbecb12e0331a680cf57aac29d9776da92"
RESULT = "3019891b7494423c670c9f790c8b1f6be5ba1a306e904ad0b92407b484e7f60d"


def recover(i, path):
    status = audit.classify(path)
    if status.startswith("missing"):
        return None
    stamp = price = 0
    for j, v in enumerate(path[:-1]):
        if v == 0:
            stamp = price = 0
        elif v < 0:
            stamp, price = j, -v
    return [i, path[0], path[-1], stamp, price]


def dataset():
    _, panels = n.load("supplement")
    tickets = []
    inputs = []
    for start in range(len(panels) - 7):
        keys = sorted(
            (k for k, v in panels[start].items() if v > 0),
            key=lambda k: n.sha(n.encode(k)),
        )[:512]
        groups = []
        for offset in range(0, len(keys), 32):
            rows = []
            targets = []
            for pos, k in enumerate(keys[offset : offset + 32], 1):
                path = [p.get(k, 0) for p in panels[start : start + 8]]
                current = recover(pos, path)
                if current is not None:
                    rows.append(current)
                if audit.classify(path) == "eligible":
                    targets.append(pos)
            check(bool(rows))
            picks = [
                n.choose([row + [0] for row in rows], mode)
                for mode in ("price", "history")
            ]
            check(set(picks[1]) == set(targets))
            tickets.append(
                [
                    start,
                    offset // 32,
                    len(rows),
                    targets,
                    *[items[0] if items else 0 for items in picks],
                ]
            )
            groups.append(rows)
        inputs.append({"groups": groups})
    return tickets, inputs


def measure():
    tickets, inputs = dataset()
    result = {
        "plan": n.sha(PLAN.read_bytes()),
        "gap": audit.RESULT,
        "worker": n.sha(n.JS.read_bytes()),
        "tickets": tickets,
        "inputs": n.sha(n.encode(inputs)),
        "browser": n.browser(inputs),
    }
    print(validate(result))
    return result


def validate(data):
    baseline = audit.verify()["groups"]["supplement"]["7"]
    before = json.loads(n.OUT.read_bytes())
    prior = before["groups"]["supplement"]["windows"]["7"]["tickets"]
    check(data["worker"] == before["worker"] == n.sha(n.JS.read_bytes()))
    check(
        data["gap"] == audit.RESULT and data["plan"] == PIN == n.sha(PLAN.read_bytes())
    )
    records = data["browser"]["records"]
    check(len(records) == 27 and len(data["tickets"]) == len(prior) == 432)
    checks = [
        {"hit": 0, "wrong": 0, "new": 0, "kept": 0, "changed": 0, "quiet": 0}
        for _ in range(4)
    ]
    count = eligible = targets = recovered = 0
    for batch, r in enumerate(records):
        rows = data["tickets"][batch * 16 : batch * 16 + 16]
        seen = n.grade_record(
            r, batch, [q for row in rows for q in (row[4], row[4], row[5], row[5])]
        )
        for j, row in enumerate(rows):
            old = prior[batch * 16 + j]
            check(row[:2] == old[:2] == [batch, j])
            check(
                old[2] <= row[2] <= 32
                and set(old[3]) <= set(row[3])
                and row[3] == sorted(set(row[3]))
            )
            count += row[2]
            eligible += len(row[3])
            targets += bool(row[3])
            recovered += int(bool(row[3]) and not old[3])
            for arm, scores in enumerate(checks):
                actual = seen[4 * j + arm]
                hit = actual in row[3]
                scores["hit"] += int(hit)
                scores["wrong"] += int(bool(actual) and not hit)
                scores["quiet"] += int(actual == 0 and not row[3])
                scores["new"] += int(not old[3] and hit)
                scores["kept"] += int(bool(old[3]) and hit)
                scores["changed"] += int(bool(old[5]) and hit and actual != old[5])
    for i, reason in enumerate(("denied", "expired", "fare")):
        n.grade_record(
            data["browser"]["controls"][reason], len(records) + i, [1] * 4, reason
        )
    check(eligible == sum(baseline[key]["eligible"] for key in ("complete", "broken")))
    check(targets == baseline["totals"]["known"])
    check(recovered == targets - baseline["totals"]["primary"])
    check(
        count
        == 13824
        - baseline["broken"]["missing_end"]
        - baseline["broken"]["missing_proof"]
    )
    return {
        "arms": dict(zip(n.ARMS, checks, strict=True)),
        "complete": count,
        "eligible": eligible,
        "targets": targets,
        "recovered": recovered,
    }


def verify():
    raw = OUT.read_bytes()
    check(n.sha(raw) == RESULT)
    return validate(json.loads(raw))


if __name__ == "__main__":
    check(sys.argv[1:] in ([], ["--replay"], ["--browser"]))
    result = verify()
    if sys.argv[1:] == ["--replay"]:
        tickets, inputs = dataset()
        data = json.loads(OUT.read_bytes())
        check(
            n.encode(tickets) == n.encode(data["tickets"])
            and n.sha(n.encode(inputs)) == data["inputs"]
        )
    if sys.argv[1:] == ["--browser"]:
        check(validate(measure()) == result)
    print(json.dumps(result))

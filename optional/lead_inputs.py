"""Build controlled seller pages and independently reload an observer's one-shot grants."""

import json
import sys
import time
from fractions import Fraction
from functools import cache
from itertools import product
from pathlib import Path

from tools import board
from tools.sale_times import require

from . import board_replay
from . import trail_agent as reader

ARMS = ("sentence", "whole", "all_json", "changed", "drop", "drop_json", "total")
ORIGIN = reader.ORIGIN
LIMIT = 100000
STYLES = ("single", "rises", "cuts")
TARGETS = tuple(i + j for i in range(10, 110, 10) for j in (3, 7))
NEGATIVE = ("restore", "freight", "sold", "revoked")
CASES = tuple(product(STYLES, TARGETS)) + (
    ("restore", 13),
    ("freight", 17),
    ("sold", 13),
    ("revoked", 17),
)
LIMITS = (1536, 0)


def now():
    return time.time_ns() // 1000000


@cache
def source():
    data = board_replay.prepare()
    out = {}
    for k in ("base", "broad", "shipping"):
        phase = data[k]
        out[k] = {r[0]: tuple(r[:-1]) for r in phase["board"]["rows"]}
        require(
            len(out[k]) == 100
            and all(r[2] + r[3] == phase["carts"][i] for i, r in out[k].items())
        )
    return out


def cost(row):
    return row[2] + row[3]


def sample(case, target):
    src = source()
    fee = target % 10 == 7
    before = src["base"].copy()
    after = before.copy()
    for i, row in src["broad"].items():
        if i != target and cost(row) > LIMIT:
            if case == "rises":
                before[i] = row
            if case == "cuts":
                after[i] = row
    if fee:
        before[target] = src["broad"][target]
    after[target] = src["shipping" if fee else "broad"][target]
    require(all(cost(r) > LIMIT for r in before.values()))
    require([i for i, r in after.items() if cost(r) <= LIMIT] == [target])
    quote = after.copy()
    if case in ("restore", "freight"):
        quote[target] = before[target]
    elif case == "sold":
        del quote[target]
    return before, after, quote


def ranked(arm, prior, items):
    rows = sorted(items.values())
    if arm == "changed":
        return sorted(rows, key=lambda r: r == prior[r[0]])
    if arm == "total":
        return sorted(rows, key=cost)
    if arm in ("drop", "drop_json"):
        return sorted(rows, key=lambda r: Fraction(cost(r), cost(prior[r[0]])))
    return rows


def page(arm, prior, items, start):
    rows = [[*r, start + 2] for r in ranked(arm, prior, items)]
    value = {"format": board.VERSION, "origin": ORIGIN, "read": start, "rows": rows}
    if arm == "sentence":
        return reader.public(
            "sentence",
            {"current": {r[0]: r for r in rows}, "start": {}, "wide": {}, "note": {}},
        ).replace("확인 " + str(reader.NOW), "확인 " + str(start))
    if arm.endswith("json"):
        return board.encode(value).decode()
    return board.visible(value).decode()


def grant(before):
    return {
        "shop": ORIGIN,
        "limit": LIMIT,
        "allowed": [[r[0], r[1]] for r in sorted(before.values())],
        "once": True,
    }


def candidate(approval, arm, text, start):
    # The test agent recognizes only this public test origin and exact formats.
    if ORIGIN not in text.splitlines()[0] and not (
        arm.endswith("json") and '"origin": "' + ORIGIN + '"' in text
    ):
        return None
    rows = reader.parse(text, arm)
    allowed = dict(approval["allowed"])
    hits = [
        row
        for row in rows
        if allowed.get(row[0]) == row[1]
        and cost(row) <= approval["limit"]
        and row[4] == start + 2
    ]
    return hits[0] if len(hits) == 1 else None


def confirm(hit, text, start):
    return bool(
        hit
        and text
        and ORIGIN in text.splitlines()[0]
        and reader.parse(text, "whole") == [hit]
        and hit[4] == start + 2
    )


def cases():
    # Alternate two independent readings for every event.
    for i, (mode, target) in enumerate(CASES):
        for limit in LIMITS[:: 1 if i % 2 == 0 else -1]:
            yield mode, target, limit


if __name__ == "__main__":
    path = Path(sys.argv[1])
    require(
        path.name == "grant.json"
        and path.parent.name.startswith("offer-lead-")
        and path.parent.parent == Path("/tmp")
    )
    before, _, _ = sample("single", TARGETS[0])
    with path.open("x") as f:
        json.dump(grant(before), f)
    print(now())

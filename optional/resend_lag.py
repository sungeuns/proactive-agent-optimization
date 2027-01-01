"""Delayed public replication and one changed coupon at each position."""

from tools import resend

from .resend_panel import PROGRESS, RESULT, doc, rows

OUT = RESULT.with_name("resend-lag.json")
STEP = PROGRESS.with_name("resend-lag-progress.json")
GRID = tuple(("open", p, [400, 1200, 2100][(p - 1) % 3]) for p in range(1, 13)) + (
    ("unseen", 11, 0),
    ("absent", 0, 0),
    ("revoked", 6, 400),
)
TIMES = {
    "once": [0],
    "twice": [0, 850],
    "three": [0, 850, 1700],
    "four": [0, 850, 1700, 2550],
    "late": [2550],
}
LANES = (*TIMES, "two", "largest", "all")


def make(case, deadline):
    _, p, _ = case
    source = rows("add")[0]
    original = doc(source, deadline)
    if p == 0:
        return [original]
    updated = [c | {"free": i == p} for i, c in enumerate(source, 1)]
    return [original, doc(updated, deadline)]


def pick(key, local, record, at):
    allowed = local["approval"]["allowed"]
    if key in ("all", "two"):
        return allowed[:2] if key == "two" else allowed
    if key == "largest":
        return [
            c["code"]
            for c in sorted(record[2]["coupons"], key=lambda c: -c["amount"])
            if c["code"] in allowed
        ]
    return [c["code"] for c in resend.plan(local, at, [record])["candidates"][:1]]


def labels():
    return [(c["code"], 110000 - c["amount"]) for c in rows("add")[0]]

"""Compare identical sale signals with and without an exact expiry, on seven desktops."""

import json
import re
import sys
from datetime import datetime, timezone

from tools import offerwatch_renew_sift as sift

from . import catch_renew_rejoin_live as lab

KINDS = ("html", "json", "seller", "expires", "time", "guard", "strict")
READY = ("direct", "paced", "tail", "json", "guard", "last", "ready")
MARGINS = {"expires": 0, "time": 550, "guard": 550, "strict": 2000}
GROUPS = {
    "ready": [
        ("near650", 2),
        ("short", -2),
        ("reprice", 4),
        ("quiet", 1),
        ("late1350", 4),
        ("single", -1),
        ("expired", 4),
        ("retract", 4),
        ("quiet", 4),
    ],
    "first": [
        ("near650", 2),
        ("single", -1),
        ("late1120", 2),
        ("expired", 2),
        ("near820", 2),
        ("late1350", 2),
    ],
    "repeat": [
        ("late1350", 2),
        ("near820", 2),
        ("expired", 2),
        ("late1120", 2),
        ("single", -1),
        ("near650", 2),
    ],
    "controls": [
        ("alone", 2),
        ("sold", 2),
        ("withdraw", 2),
        ("high", 2),
        ("cancel", 2),
    ],
}


def lanes(group):
    if group == "ready":
        return READY
    return KINDS[::-1] if group == "repeat" else KINDS


def hold_ms(case):
    if case.startswith(("near", "late")):
        return int(case[4:])
    if case in ("retract", "reprice"):
        return 1350
    return 1100 if case == "single" else 650


def delays(case, kind):
    if kind in ("last", "ready"):
        return hold_ms(case), 0
    return 0, hold_ms(case)


def schedule(case, phase, base):
    if case == "expired":
        yield from lab.schedule(case, phase, base)
    elif case in ("single", "short", "quiet"):
        yield from lab.schedule("open", phase, base)
    elif case in ("retract", "reprice"):
        yield from lab.schedule("open", -1, base)
        correction = {"id": 10, "sale": None}
        if case == "reprice":
            correction.update(sale=95001, start=base - 1, end=base + 3, stock=7)
        yield base + 0.35, correction
        yield from lab.schedule("open", phase, base)
    else:
        # The sale expires naturally at R+1. Do not publish an extra expiry event.
        yield from lab.schedule("open", -3, base)
        if case == "cancel":
            # Cancel the only sale while its first signal waits in the agent.
            yield base + 0.25, {"id": 10, "sale": None}
        elif case != "alone":
            yield from lab.schedule(case, phase, base)


def selections(kind, cursor, head):
    assert kind in KINDS or kind in READY
    return lab.selections("tail" if kind == "tail" else "latest", cursor, head)


def policy(kind):
    return {"ready": "guard", "last": "seller", "tail": "json"}.get(kind, kind)


def render(kind, seq, rows):
    # The same constrained first three columns apply to all formats.
    sift.event("json", seq, [row[:3] for row in rows])
    if kind == "time":
        table = "".join(
            f"<tr><td>{i}</td><td>{sku}</td><td>{total}</td>"
            f'<td><time datetime="{end}">{end}</time></td></tr>'
            for i, sku, total, end in rows
        )
        text = f"<table>{table}</table>"
    else:
        text = json.dumps(rows, separators=(",", ":"))
    return f"id: {seq}\ndata: {text}\n\n".encode("ascii")


def frame(kind, seq, snapshot, opened=0):
    kind = policy(kind)
    if kind in ("init", "seller"):
        return lab.frame(kind, seq, snapshot, opened)
    page = lab.api.parse(json.dumps(snapshot).encode(), lab.api.BULLETIN)
    rows = sift.rows(page)
    if kind in ("html", "json"):
        return sift.event(kind, seq, rows)
    for row in rows:
        end = page.items[row[0]].end
        row.append(
            datetime.fromtimestamp(end, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        )
    return render(kind, seq, rows)


TIME = re.compile(
    r"<tr><td>([0-9]{1,10})</td><td>([A-Za-z0-9._-]{1,80})</td>"
    r'<td>([0-9]{1,16})</td><td><time datetime="([0-9TZ:-]{20})">\4</time></td></tr>'
)


def matches(kind, content, seq, local, now):
    kind = policy(kind)
    if kind in ("html", "json", "seller", "init"):
        return sift.match("html" if kind == "html" else "json", content, seq, local)
    sift.require(kind in MARGINS and type(content) is bytes and len(content) <= 65536)
    if kind == "time":
        rows = [
            [int(i), sku, int(t), end]
            for i, sku, t, end in TIME.findall(content.decode("ascii"))
        ]
    else:
        rows = json.loads(content.removeprefix(f"id: {seq}\ndata: ".encode()))
    sift.require(type(rows) is list and len(rows) <= 300)
    keep = []
    for row in rows:
        sift.require(type(row) is list and len(row) == 4 and type(row[3]) is str)
        dt = datetime.strptime(row[3], "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
        sift.require(row[3] == dt.strftime("%Y-%m-%dT%H:%M:%SZ"))
        if int(dt.timestamp()) * 1000 - now > MARGINS[kind]:
            keep.append(row[:3])
    sift.require(content == render(kind, seq, rows))
    return sift.match("json", sift.event("json", seq, keep), seq, local)


if __name__ == "__main__":
    lab.main(sys.modules[__name__])

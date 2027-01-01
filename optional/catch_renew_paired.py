"""Fixed, matched storefront encodings over the same archived cart results."""

import itertools
import json
import subprocess
import tempfile
from pathlib import Path

from tools import offerwatch_renew_show as show

from . import catch_renew_clerk as shop
from . import catch_renew_show as screen

ROOT, need, sha = screen.ROOT, screen.need, screen.sha
watch = show.watch
p = watch.p
OUT = screen.OUT.with_name("catch-renew-paired.json")
PIN = "4a7e81cce6e686ec709774209815365a4b78d69d9f5414b096251b507525107f"
MODES = ("html", "offers", "text", "marked")
PAIRS = ((1, 4), (4, 7), (7, 9), (9, 12), (8, 9))


def sources():
    files = (
        "optional/catch_renew_paired_live.cjs",
        "tools/offerwatch_renew_show_browser.js",
        "research/catch-renew-paired-plan.ko.md",
    )
    return {
        **screen.sources(),
        **{f: sha((ROOT / f).read_bytes()) for f in files},
        "clerk": shop.PIN,
    }


def design():
    record = shop.read()
    shop.audit(record)
    raw = record["raw"]
    for i, (first, last) in enumerate(PAIRS):
        for j, zone in enumerate(shop.ZONES):
            key, rows = watch.parse(raw["csv"][zone])
            carts = [
                f["zones"][j]["guest"]["cart"] for f in raw["frames"][first - 1 : last]
            ]
            positive = (
                any(c[0] == 201 and c[3] > 100000 for c in carts[:-1])
                and carts[-1][0] == 201
                and carts[-1][3] <= 100000
            )
            for k in range(4):
                mode = MODES[(i * 2 + j + k) % 4]
                meta = [zone, first, last, mode, positive]
                yield meta, key, rows[first - 1 : last], carts[-1]


def documents(case, offset):
    meta, key, rows, _cart = case
    mode = meta[3]
    shifted = [[r, t + offset, u, f, ok, end + offset] for r, t, u, f, ok, end in rows]
    records = [x[:4] for x in shifted[1:-1] if x[4]]
    page = p.article(key, shifted[-1], mode, records)
    current, past = p.read(page, key, mode, *shifted[-1][:2])
    need(
        current == shifted[-1]
        and past == (records if mode in ("text", "marked") else [])
    )

    def csv(rows):
        return (
            watch.postage.HEADER
            + "\n"
            + "\n".join(
                ",".join(map(str, [*key, r, t, u, f, int(ok), end]))
                for r, t, u, f, ok, end in rows
            )
        )

    return (
        page,
        csv(shifted[:1]),
        csv([x + [True, x[1] + 30000] for x in past] + [current]),
    )


def attempt(proc, case, path):
    meta, key, rows, cart = case
    offset = watch.now() - rows[-1][1] - 100
    page, first, update = documents(case, offset)
    watch.start(path, first, 100000, True)
    req = watch.sync(path, update)
    row = {
        "meta": meta,
        "shift": offset,
        "body": len(page.encode()),
        "source": sha(page.encode()),
        "status": req["status"],
    }
    if req["status"] != "ask":
        need(show.claim(path) == watch.EMPTY)
        return row
    checked = watch.now()
    ready = watch.confirm(
        path,
        {
            "ticket": req["ticket"],
            "scope": key,
            "revision": meta[2],
            "checked": checked,
            "unit": cart[1],
            "fee": cart[2],
            "available": cart[0] == 201,
            "until": rows[-1][-1] + offset,
        },
    )
    need(ready["status"] == "ready")
    before = watch.now()
    handle = show.claim(path, 6500)
    need(show.check(path, handle))
    # Neither temporary ownership token leaves this process.
    packet = {k: handle[k] for k in ("status", "message", "lease_until")}
    print(p.pack(packet), file=proc.stdin, flush=True)
    label, points, done = json.loads(proc.stdout.readline())
    receipt = show.finish(path, handle, points)
    returned = watch.now()
    if receipt["status"] == "confirmed":
        need(show.receipt(path, handle["event"]) == receipt)
    row.update(
        clock=[checked, before, handle["lease_until"], done, returned],
        label=label,
        samples=points,
        confirm=receipt["status"],
        again=show.claim(path)["status"],
    )
    return row


def live():
    with (
        tempfile.TemporaryDirectory() as home,
        subprocess.Popen(
            ["node", "optional/catch_renew_paired_live.cjs"],
            cwd=ROOT,
            text=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as proc,
    ):
        main = {"browser": proc.stdout.readline().strip(), "rows": []}
        for i, case in enumerate(design()):
            row = attempt(proc, case, Path(home).resolve() / f"{i}.db")
            main["rows"].append(row)
            print(row["meta"], row["status"], row.get("confirm"), flush=True)
        proc.stdin.close()
        need(proc.wait(timeout=10) == 0)
    return {"inputs": sources(), "main": main}


def audit(record):
    need(record["inputs"] == sources() and record["main"]["browser"])
    result = {}
    for row, case in zip(record["main"]["rows"], design(), strict=True):
        meta, key, rows, cart = case
        _zone, first, last, mode, expected = meta
        page, _, _ = documents(case, row["shift"])
        need(
            row["meta"] == meta
            and row["body"] == len(page.encode())
            and row["source"] == sha(page.encode())
        )
        status = row["status"]
        need(status in ("ask", "skip", "incomplete"))
        label = "first" if first == 8 else "return"
        tally = result.setdefault(label, {}).setdefault(
            mode,
            {
                "eligible": 0,
                "hit": 0,
                "wrong": 0,
                "asks": 0,
                "bytes": 0,
                "incomplete": 0,
            },
        )
        tally["eligible"] += expected
        tally["bytes"] += row["body"]
        tally["incomplete"] += status == "incomplete"
        if status != "ask":
            need(set(row) == {"meta", "shift", "body", "source", "status"})
            continue
        tally["asks"] += 1
        a, b, limit, end, at = row["clock"]
        t = rows[-1][1] + row["shift"]
        need(t <= a <= b <= limit <= t + 30000 and b <= end <= at)
        required = f"{key[1]} · {last}판 · 배송 포함 {cart[3]:,}원"
        points = row["samples"]
        visible = (
            row["label"] == required
            and len(points) >= 8
            and b <= points[0]
            and points[-1] <= end
            and points[-1] - points[0] >= 1000
            and all(type(v) is int for v in points)
            and all(0 < y - x <= 150 for x, y in itertools.pairwise(points))
        )
        if row["confirm"] == "confirmed":
            need(visible and row["again"] == "empty")
        ok = visible and at < limit and row["confirm"] == "confirmed"
        tally["hit"] += int(expected and ok)
        tally["wrong"] += int(not expected and bool(points))
    return result


def verified():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    return audit(json.loads(raw))


if __name__ == "__main__":
    print(verified())

"""Measure actual requests for an ordered 2+1 selection in an isolated store."""

import sqlite3
from contextlib import closing
from dataclasses import asdict
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import lantern_blend as b

from . import lantern_blend_shop as s
from . import lantern_duet_run as d
from .lantern_duet_run import e, millis, r, require, shop, t, x

PLAN = "research/lantern-blend-scale-plan.ko.md"
MODES = ("pairs", "primary", "all", "linear")
BUDGET = 297700


def inputs():
    return d.sources() | {
        k: e.sha(k)
        for k in (s.PHP, "optional/lantern_blend_shop.py", "tools/lantern_blend.py")
    }


def sources():
    return inputs() | {
        k: e.sha(k) for k in (PLAN, "optional/lantern_blend_scale_run.py")
    }


def catalog(client, ids):
    data, log = shop.s.fetch(client, shop.s.path(ids[50:70]))
    pairs = [[row["id"], row["sku"]] for row in data]
    require(pairs == [[ids[i - 1], f"TEA-{i}"] for i in s.CATALOG], "Wrong catalog")
    return {**log, "pairs": pairs}


def phase(client, ids, page, options, seen, path, source, k, stage, prior):
    start = millis()
    plan = d.agent.Plan(page, options, False, 1)
    grant = b.Grant(plan, "html", "first", 2)
    reads = []
    carts = []
    raw = None

    def fetch(route):
        nonlocal raw
        require(route == page.path(), "Unapproved route")
        entry = r.read(client, page)
        response = s.raw(entry, page)
        if raw is None:
            raw = entry["data"]
        require(
            raw == entry.pop("data")
            and entry["cache"] == "private, no-store, max-age=0",
            "Different observations",
        )
        reads.append(entry)
        return response

    def quote(lines, code):
        require(not carts and code == source["code"].lower(), "Guest budget")
        result, bill = d.guest(client, seen, lines, options, source)
        carts.append(bill)
        return result

    def load():
        return t.parse(page.body(*fetch(page.path())), "html")

    def scan():
        current = None
        for i, j in permutations(s.DESC, 2):
            if k == "pairs" or (k == "primary" and i != current) or current is None:
                public = load()
                current = i
            lines = s.lines(ids, i, j)
            totals = t.estimates(public, lines)
            if any(bill <= BUDGET for _, bill in totals):
                return public, lines
        return None

    candidate = None
    if k == "linear":
        cfg = {"clock": millis, "fetch": fetch, "permitted": lambda g: g == grant}
        with closing(sqlite3.connect(path)) as db:
            if stage == 0:
                b.enroll(db, grant, **cfg)
            else:
                status, candidate = b.wake(db, grant, read_cart=quote, **cfg)
                require(
                    status == ("ready" if stage == 2 else "unchanged"),
                    "Linear candidate",
                )
        if stage == 2:
            count = client.count
            with closing(sqlite3.connect(path)) as db:
                require(
                    b.wake(db, grant, read_cart=quote, **cfg) == ("spent", None)
                    and count == client.count,
                    "Repeat",
                )
    else:
        match = scan()
        if stage == 0:
            prior[k] = match is not None
        elif match and not prior[k]:
            obj, lines = match
            w = next(w for w in options if w.item == lines[0][0])
            _, _, before, after = quote(lines, obj["code"].lower())
            base, total = t._verify(
                obj, lines, w.watch(obj["code"], obj["end"]), before, after
            )
            require(total <= BUDGET and load() == obj, "Stale quote")
            candidate = {
                "sku": t.caption(lines),
                "coupon": obj["code"],
                "krw": total,
                "without": base,
                "until": obj["end"] * 1000,
            }
    require(bool(candidate) == (stage == 2), "Unexpected stage")
    finish = millis()
    print("stage", stage, k, len(reads), len(carts), finish - start, flush=True)
    return {
        "start": start,
        "finish": finish,
        "data": raw,
        "reads": reads,
        "carts": carts,
        "candidate": candidate,
    }


def measure():
    hashes = sources()
    with (
        patch.object(shop, "router", s.router),
        shop.shop() as (ask, versions, client, setup),
        TemporaryDirectory() as folder,
    ):
        ids = setup["ids"]
        pages = x.pages(ask, client)
        vary = s.control(ask, client, "vary")
        public = catalog(client, ids)
        create = s.control(
            ask, client, "create", seconds=600, members=s.CATALOG, limit=2
        )
        options = s.watches(ids, millis(), s.DESC, BUDGET)
        path = Path(folder) / "private.db"
        seen = set()
        prior = {}
        stages = []
        for i in range(3):
            code = create["code"]
            current = (
                s.control(ask, client, "edit", code=code, members=s.CATALOG, limit=0)
                if i == 2
                else s.control(ask, client, "audit", code=code)
            )
            grid = []
            if i != 1:
                for a, j in permutations(s.DESC, 2):
                    _, bill = d.guest(
                        client, seen, s.lines(ids, a, j), options, current
                    )
                    grid.append(bill)
                    if len(grid) % 95 == 0:
                        print("grid", i, len(grid), flush=True)
            order = MODES[i:] + MODES[:i]
            logs = {
                k: phase(
                    client, ids, pages[1], options, seen, path, current, k, i, prior
                )
                for k in order
            }
            stages.append(
                {"current": current, "grid": grid, "arms": logs, "order": list(order)}
            )
        drop = s.control(ask, client, "drop")
        require(
            hashes == sources() and drop["finish"] < create["end"] * 1000,
            "Source or deadline",
        )
        return {
            "writer": "blend-scale",
            "setup": setup,
            "versions": versions,
            "pages": [asdict(pg) for pg in pages],
            "catalog": public,
            "vary": vary,
            "create": create,
            "stages": stages,
            "drop": drop,
            "requests": client.count,
            "guests": len(seen),
            "orders": ask("orders")["count"],
            "sources": hashes,
        }


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())

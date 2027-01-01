"""Independent local subscriptions in front of one opt-in synthetic WooCommerce page."""

import sqlite3
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from unittest.mock import patch

from tools import lantern_wave as wave

from . import lantern_wave_shop as public
from .lantern_blend_run import b, d, e, millis, require, s, scale, shop, x

PLAN = "research/lantern-wave-plan.ko.md"
SIZES = (1, 10, 100)
COUNTS = (0, 1, 6, 7)
BUDGET = 297700
CAPTURE = tuple(str(i) for i in range(max(COUNTS)))


def sources():
    return scale.sources() | {
        k: e.sha(k)
        for k in (
            PLAN,
            public.PHP,
            "optional/lantern_wave_shop.py",
            "tools/lantern_wave.py",
            "optional/lantern_wave_run.py",
        )
    }


def buyer(ids, page, start, i, k):
    # An individual order and threshold; these never travel in the page request.
    at = (7 * i) % 20
    order = s.DESC[at:] + s.DESC[:at]
    budget = BUDGET - int((37 * i + 17) % 100 >= k)
    opts = s.watches(ids, start, order, budget)
    return b.Grant(d.agent.Plan(page, opts, True, 1), "json", "first", 1)


def reference(client, seen, ids, start, offer):
    opts = s.watches(ids, start, s.DESC, BUDGET)
    return d.guest(client, seen, s.lines(ids, 51, 52), opts, offer)[1]


def reply(page, entry):
    return wave.Reply(
        page.merchant,
        entry["path"],
        entry["data"],
        tuple(map(tuple, entry["headers"])),
        True,
    )


def show(displays, outputs, info):
    labels = CAPTURE[: max(1, len(outputs))]
    screens, blank = ({k: bank[k] for k in labels} for bank in displays)

    def badge(c, n):
        return (
            f"{d.run.SKU}   ·   {c}",
            f"배송 포함  쿠폰 없이 312,700원  ·  적용 {n:,}원",
        )

    arms = {k: {"candidate": out, "status": "ready"} for k, out in zip(labels, outputs)}
    if not outputs:
        arms["0"] = {"candidate": None}
    with (
        patch.object(d.run, "TARGET", BUDGET),
        patch.object(d.run, "badge", badge),
        patch.object(d, "MODES", labels),
    ):
        return d.show(
            (screens, blank), arms, "TEA-51×2 + TEA-52×1", info, BUDGET, 312700
        )


def phase(client, ids, seen, page, folder, when, info, k, g, registering):
    readers = [buyer(ids, page, when, i, k) for i in range(100)]
    opened = millis()
    lock = Lock()
    reads = []
    body = None
    attempts = []
    groups = []

    def allowed(pg):
        return pg == page

    def load(route):
        nonlocal body
        with lock:
            require(route == page.path(), "Wrong route")
            obs = public.read(client, page)
            out = reply(page, obs)
            if body is None:
                body = out.data
            require(obs.pop("data") == body, "Different public pages")
            reads.append(obs)
            return out

    options = {"load": load, "permitted": allowed, "clock": millis}

    def direct(path):
        require(path == page.path(), "Unapproved route")
        return wave.fresh(page, **options)

    def worker(i):
        grant = readers[i]
        path = Path(folder) / f"{g}-{i}.db"

        def run(fetch):
            first = millis()
            pre = []
            passes = []

            def observe(route):
                start = millis()
                result = fetch(route)
                pre.append([start, millis()])
                return result

            def consent(owner):
                require(owner == grant, "Crossed authority")
                passes.append(True)
                return True

            def quote(lines, code):
                with lock:
                    require(
                        not registering
                        and code == info["code"].lower()
                        and lines == s.lines(ids, 51, 52)
                        and grant.plan.watches[0].ceiling == BUDGET
                        and all(index != i for index, _ in attempts),
                        "Bad guest",
                    )
                    result, bill = d.guest(
                        client, seen, lines, grant.plan.watches, info
                    )
                    attempts.append([i, bill])
                    return result

            cfg = {"fetch": observe, "permitted": consent, "clock": millis}
            with closing(sqlite3.connect(path)) as db:
                if registering:
                    b.enroll(db, grant, **cfg)
                    status, value = "enrolled", None
                else:
                    status, value = b.wake(db, grant, read_cart=quote, **cfg)
                [state] = db.execute(
                    "SELECT baseline IS NOT NULL,used,last,state FROM ranked"
                )
            return {
                "start": first,
                "finish": millis(),
                "observations": pre,
                "checks": len(passes),
                "status": status,
                "candidate": value,
                "state": list(state),
            }

        return run

    outcomes = []
    for a in range(0, 100, g):
        lo = len(reads)
        tasks = tuple(worker(i) for i in range(a, a + g))
        values = wave.collect(page, tasks, **options) if g > 1 else [tasks[0](direct)]
        groups.append([lo, len(reads)])
        outcomes.extend(values)
    finished = millis()
    repeat = []
    if not registering:
        count = client.count

        def unexpected(*_):
            raise RuntimeError("Duplicate I/O")

        for i, grant in enumerate(readers):
            with closing(sqlite3.connect(Path(folder) / f"{g}-{i}.db")) as db:
                again = b.wake(
                    db,
                    grant,
                    clock=millis,
                    permitted=unexpected,
                    fetch=unexpected,
                    read_cart=unexpected,
                )
                require(again[1] is None, "Repeated candidate")
                repeat.append(again[0])
        require(count == client.count, "Repeat I/O")
    winners = [i for i, res in enumerate(outcomes) if res["candidate"] is not None]
    require(len(winners) <= len(CAPTURE), "Unexpected alerts")
    print(
        k,
        g,
        "registration" if registering else "return",
        len(reads),
        len(attempts),
        len(winners),
        finished - opened,
        flush=True,
    )
    return {
        "start": opened,
        "finish": finished,
        "body": body,
        "reads": reads,
        "groups": groups,
        "carts": attempts,
        "people": outcomes,
        "winners": winners,
        "repeat": repeat,
    }


def trial(ask, client, ids, pages, displays, seen, i):
    n = COUNTS[i]
    page = pages[2]
    order = SIZES[i % 3 :] + SIZES[: i % 3]
    before = s.control(ask, client, "create", limit=2, members=s.CATALOG, seconds=120)
    code = before["code"]
    private = public.read(client, page)
    grant = public.permit(ask, client, code, True)
    primary = public.read(client, pages[1])
    when = millis()
    first = reference(client, seen, ids, when, before)
    with TemporaryDirectory() as folder:
        baseline = {
            str(g): phase(client, ids, seen, page, folder, when, before, n, g, True)
            for g in order
        }
        after = s.control(ask, client, "edit", limit=0, members=s.CATALOG, code=code)
        last = reference(client, seen, ids, when, after)
        arms = {}
        for g in reversed(order):
            unit = phase(client, ids, seen, page, folder, when, after, n, g, False)
            unit["lanes"] = show(
                displays,
                [unit["people"][i]["candidate"] for i in unit["winners"]],
                after,
            )
            unit["closed"] = millis()
            arms[str(g)] = unit
    revoke = public.permit(ask, client, code, False)
    closed = public.read(client, page)
    drop = s.control(ask, client, "drop")
    require(drop["finish"] < after["end"] * 1000, "Expired cohort")
    return {
        "k": n,
        "before": before,
        "private": private,
        "grant": grant,
        "primary": primary,
        "when": when,
        "initial": first,
        "order": list(order),
        "baseline": baseline,
        "after": after,
        "actual": last,
        "arms": arms,
        "revoke": revoke,
        "closed": closed,
        "drop": drop,
    }


def measure():
    hashes = sources()
    with (
        patch.object(shop, "router", public.router),
        shop.shop() as (ask, versions, client, setup),
        patch.object(d.run, "MODES", CAPTURE),
        d.run.desktops() as displays,
    ):
        ids = setup["ids"]
        pages = x.pages(ask, client)
        vary = s.control(ask, client, "vary")
        catalog = scale.catalog(client, ids)
        seen = set()
        rows = [
            trial(ask, client, ids, pages, displays, seen, i)
            for i in range(len(COUNTS))
        ]
        require(hashes == sources(), "Source drift")
        return {
            "writer": "wave",
            "sources": hashes,
            "versions": versions,
            "setup": setup,
            "pages": [asdict(p) for p in pages],
            "vary": vary,
            "catalog": catalog,
            "rows": rows,
            "guests": len(seen),
            "requests": client.count,
            "orders": ask("orders")["count"],
        }


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())

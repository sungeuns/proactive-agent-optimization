"""Real guest quotes on changed coupon membership. Synthetic WordPress fixture only."""

import shutil
from dataclasses import asdict
from unittest.mock import patch

from tools import lantern_board_digest as d

from . import lantern_board_history as history
from . import lantern_board_run as base
from .lantern_board_run import (
    fetch,
    lab,
    millis,
    prior,
    require,
    run,
    sha,
    shop,
)

PLAN = "research/lantern-board-digest-plan.ko.md"
PHP = "optional/lantern_board_digest.php"
POSITIONS = (1, 10, 11, 100, 101, 151)
POLICIES = {"one": 1, "ten": 10, "hundred": 100, "new": 151, "pair": 151, "plain": 151}
original = shop.router


def sources():
    return base.sources() | {
        f: sha(f)
        for f in (
            PHP,
            PLAN,
            "tools/lantern_board_digest.py",
            "optional/lantern_board_digest_run.py",
            "optional/lantern_board_history.py",
            "results/measured/lantern-board-history.json",
        )
    }


def router(dest, source):
    result = original(dest, source)
    shutil.copyfile(
        lab.ROOT / PHP,
        dest / "wordpress/wp-content/mu-plugins/lantern_board_digest.php",
    )
    return result


def sizes():
    peaks = []
    for seller in history.load()["sellers"].values():
        for day in seller["windows"].values():
            for row in day:
                lens = sorted(
                    t[2]
                    for t in row[-1]
                    if t[3] > 0 and t[2] <= 100 and t[5]
                    for _ in range(t[-1])
                )
                if len(lens) == 151:
                    peaks.append(lens)
    (peak,) = peaks
    require(sum(peak) == 450, "Scope of the observed peak")
    peak.remove(2)
    return peak


def allocation(ids, lens):
    # No real product identities are used. Distribute 448 associations over
    # 441 synthetic neighbours, wrapping around at the end of the catalog.
    pool = ids[:220] + ids[221:]
    at = 0
    rows = []
    for n in lens:
        rows.append(sorted((pool + pool)[at : at + n]))
        at += n
    return rows


def cases():
    for i, pos in enumerate(POSITIONS):
        for k in ("new", "added") if i % 2 else ("added", "new"):
            yield k, pos
    for k in ("existing", "denied", "absent"):
        yield k, 1


def members(ids, kind, after):
    if kind == "new" and not after:
        return []
    pair = [ids[0], ids[220]]
    if kind == "absent":
        return [ids[0], ids[1]]
    return pair if after or kind == "existing" else pair[:1]


def post(ask, client, **args):
    ask("versions", digest=args)
    return shop.store.read(client.metrics.with_name("digest.json"))


def body(ids, background, offer, pos):
    rows = background["rows"].copy()
    if offer:
        rows.insert(pos - 1, offer["rows"][0])
    skus = {
        i: lab.SKU if index == 221 else f"TEA-{index}" for index, i in enumerate(ids, 1)
    }
    cards = tuple(
        d.b.Board(
            o["code"], o["end"], tuple((pid, skus[pid]) for pid in o["members"]), True
        )
        for o in rows
    )
    return d.Digest(cards).render(public=True)


def choose(watch, before, after, name, now):
    marked = name != "plain"
    return d.change(
        watch,
        base.forms(before)[marked],
        base.forms(after)[marked],
        now,
        marked=marked,
        permitted=True,
        policy="code" if name == "new" else "pair",
        limit=POLICIES[name],
    )


def trial(ask, client, ids, source, displays, background, kind, pos):
    initial = fetch(client, source, "item")
    watch = base.watch_for(initial["data"], initial["start"], {"kind": kind})
    grant = {"start": watch.start, "until": watch.until, "zone": "KR"}
    old = members(ids, kind, False)
    previous = post(ask, client, lists=[old], denied=False) if old else None
    stage = post(ask, client, html=body(ids, background, previous, pos))
    enrollment = fetch(client, source, "page")
    before = source.body("local", enrollment["path"], True, enrollment["data"])
    args = {}
    reference = None
    if previous:
        row = previous["rows"][0]
        reference = lab.quote(client, row["code"], grant, row["end"])
        require(
            reference["total"] == (lab.TARGET if kind == "existing" else None),
            "Unexpected initial cart",
        )
        args = {"prior": row["code"]}
    current = post(
        ask, client, lists=[members(ids, kind, True)], denied=kind == "denied", **args
    )
    row = current["rows"][0]
    publication = post(ask, client, html=body(ids, background, current, pos))
    truth = lab.quote(client, row["code"], grant, row["end"])
    require(
        truth["total"] == (None if kind in ("absent", "denied") else lab.TARGET),
        "Unexpected final cart",
    )
    observed = fetch(client, source, "page")
    after = source.body("local", observed["path"], True, observed["data"])
    require(
        before.rstrip() == body(ids, background, previous, pos)
        and after.rstrip() == body(ids, background, current, pos),
        "Rendered drift",
    )
    lanes = {}
    for name in POLICIES:
        now = millis()
        lanes[name] = {
            "at": now,
            "choice": choose(watch, before, after, name, now),
            "send": None,
        }
    quote, trace = prior.display(*displays, lanes, client, grant)
    if any(trace.values()):
        gold = run.calibrate(*displays, row["code"])
    for k, lane in lanes.items():
        samples = trace[k]
        if samples:
            lane["first"], lane["ms"] = run.longest(samples, gold[k], row["end"] * 1000)
            lane["different"] = any(
                px not in (gold[k], displays[1][k]) for _, px in samples
            )
        else:
            lane.update(first=None, ms=0, different=False)
    return {
        "kind": kind,
        "pos": pos,
        "initial": initial,
        "previous": previous,
        "stage": stage,
        "enrollment": enrollment,
        "reference": reference,
        "current": current,
        "publication": publication,
        "truth": truth,
        "observed": observed,
        "lanes": lanes,
        "quote": quote,
    }


def measure():
    hashes = sources()
    lens = sizes()
    rows = []
    with (
        patch.object(shop, "router", router),
        shop.shop() as (ask, versions, client, setup),
        patch.object(run, "MODES", tuple(POLICIES)),
        run.desktops() as displays,
    ):
        ids = setup["ids"]
        source = shop.clear(ask, client)
        background = post(ask, client, lists=allocation(ids, lens), denied=False)
        print("ready", flush=True)
        for kind, pos in cases():
            case = trial(ask, client, ids, source, displays, background, kind, pos)
            rows.append(case)
            print(
                kind,
                pos,
                case["observed"]["wire"],
                [k for k, v in case["lanes"].items() if v["ms"] >= 500],
                flush=True,
            )
        require(hashes == sources(), "Source drift")
        return {
            "writer": "digest",
            "setup": setup,
            "versions": versions,
            "sources": hashes,
            "source": asdict(source),
            "background": background,
            "requests": client.count,
            "orders": ask("orders")["count"],
            "rows": rows,
        }


if __name__ == "__main__":
    prior.res.exp.clock.keep(measure())

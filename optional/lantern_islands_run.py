"""Two local renderers, a getter cross-check and a static control under one policy."""

import shutil
import time
from dataclasses import asdict
from unittest.mock import patch

from tools import lantern_islands as agent
from tools import lantern_islands_plugin as plugin

from . import lantern_return_run as r
from .lantern_return_run import d, e, lab, millis, require, run, shop

PHP = "optional/lantern_islands.php"
PLAN = "research/lantern-islands-plan.ko.md"


def router(dest, source):
    route = r.router(dest, source)
    plugin.install(dest)
    shutil.copyfile(
        lab.ROOT / PHP, dest / "wordpress/wp-content/mu-plugins/lantern_islands.php"
    )
    return route


def command(ask, client, op, **kwargs):
    ask("versions", islands={"op": op, **kwargs})
    return shop.store.read(client.metrics.with_name("islands-log.json"))


def pages(ask, client):
    static = shop.clear(ask, client)
    store = r.control(ask, client, "setup")
    command(ask, client, "install")
    return (static, *(d.b.Page(**k) for k in store["pages"]))


def read(client, page, recheck=False):
    if not recheck:
        return r.read(client, page)
    flag = client.metrics.with_name("verify-islands")
    require(
        flag.resolve() == flag
        and flag.parent.parent.name == "tmp"
        and flag.parent.name.startswith("ow-wc-")
        and not flag.exists(),
        "Not the lab",
    )
    flag.touch(mode=0o600, exist_ok=False)
    try:
        return r.read(client, page)
    finally:
        flag.unlink()


def approve(ask, client, bg):
    return r.control(ask, client, "approve", codes=[row["code"] for row in bg["rows"]])


def sources():
    return r.sources() | {
        f: e.sha(f)
        for f in (
            PHP,
            PLAN,
            "tools/lantern_islands.py",
            "tools/lantern_islands_plugin.py",
            "tools/lantern_board_watch.py",
            "optional/lantern_islands_run.py",
            "woocommerce/offerwatch-islands/offerwatch-islands.php",
            "woocommerce/offerwatch-islands/readme.txt",
        )
    }


FAULTS = {
    "email": ("email", "clear-email"),
    "collision": ("collision", "unique"),
    "hidden": ("hidden", "visible"),
    "amount": ("amount", "reset-amount"),
    "private": ("private", "published"),
    "bridge": ("email", "clear-email"),
    "overlap": ("email", "clear-email"),
    "unknown": ("mixed", "valid"),
}
ROUTES = ("static", "old", "bulk", "recheck")
LANES = (*ROUTES, "plain")
SPRINT = ("static", "old", "bulk", "bulk", "old", "static")
VISIBLE = ("clean", "email", "collision", "hidden", "amount", "private")


def cases():
    for n in (1, 10, 100, 151):
        for reverse in (False, True):
            yield n, "clean", reverse
    for i, k in enumerate((*FAULTS, "denied", "existing")):
        yield 151, k, bool(i % 2)


def pair(ids, kind):
    return [ids[1 if kind == "bridge" else 60], ids[220]]


def fixture_rows(bg, n, offer):
    return {"rows": [*bg["rows"][: n - 1], offer["rows"][0]]}


def oracle(ids, bg, n, kind, current, *, skip_only=False):
    """Seller review using a fixed-point set union, independent of the PHP graph."""
    if kind == "unknown":
        return ""
    rows = fixture_rows(bg, n, current)["rows"]
    if kind == "overlap":
        rows[0] = {**rows[0], "members": [ids[220]]}
    blocked = {0} if kind in FAULTS else {n - 1} if kind == "denied" else set()
    if blocked and not skip_only:
        while True:
            shared = {i for k in blocked for i in rows[k]["members"]}
            more = {k for k, v in enumerate(rows) if shared.intersection(v["members"])}
            if more == blocked:
                break
            blocked = more
    selected = {"rows": [v for k, v in enumerate(rows) if k not in blocked]}
    return (agent.WARNING if blocked else "") + e.body(ids, selected, None, 1)


def offer(watch, before, after, name, now):
    if name == "old":
        return d.change(watch, before, after, now, marked=True, permitted=True)
    if name == "plain":
        before = e.base.forms(before)[False]
        after = e.base.forms(after)[False]
    return agent.change(
        watch, before, after, now, marked=name != "plain", permitted=True
    )


def show(displays, lanes, client, grant, row):
    quote, trace = e.prior.display(*displays, lanes, client, grant)
    if any(trace.values()):
        gold = run.calibrate(*displays, row["code"])
    for k, lane in lanes.items():
        if trace[k]:
            lane["first"], lane["ms"] = run.longest(
                trace[k], gold[k], row["end"] * 1000
            )
            lane["different"] = any(
                px not in (gold[k], displays[1][k]) for _, px in trace[k]
            )
        else:
            lane.update(first=None, ms=0, different=False)
    return quote


def frame(ask, client, ids, bg, paths, n, kind):
    static, _old, new = paths
    initial = e.fetch(client, static, "item")
    watch = e.base.watch_for(initial["data"], initial["start"], {"kind": kind})
    grant = {"start": watch.start, "until": watch.until, "zone": "KR"}
    targets = pair(ids, kind)
    previous = e.post(
        ask,
        client,
        lists=[targets if kind == "existing" else targets[:1]],
        denied=False,
    )
    row = previous["rows"][0]
    approved = approve(ask, client, fixture_rows(bg, n, previous))
    build = command(ask, client, "build")
    baseline = read(client, new)
    expected = e.body(ids, fixture_rows(bg, n, previous), None, 1)
    require(r.content(baseline) == expected, "Incorrect registration")
    reference = lab.quote(client, row["code"], grant, row["end"])
    require(
        reference["total"] == (lab.TARGET if kind == "existing" else None),
        "Initial cart drift",
    )
    current = e.post(
        ask, client, lists=[targets], denied=kind == "denied", prior=row["code"]
    )
    overlap = None
    if kind == "overlap":
        overlap = e.post(
            ask, client, lists=[[ids[220]]], denied=False, prior=bg["rows"][0]["code"]
        )
    fault = None
    if kind in FAULTS:
        fault = r.control(ask, client, "probe", case=FAULTS[kind][0])
    truth = lab.quote(client, row["code"], grant, row["end"])
    require(
        truth["total"] == (None if kind == "denied" else lab.TARGET), "Final cart drift"
    )
    correct = oracle(ids, bg, n, kind, current)
    saved = command(ask, client, "static", html=correct)
    record = {
        "initial": initial,
        "previous": previous,
        "approved": approved,
        "build": build,
        "baseline": baseline,
        "reference": reference,
        "current": current,
        "overlap": overlap,
        "fault": fault,
        "truth": truth,
        "saved": saved,
    }
    return record, watch, grant, row, correct


def compare(ask, client, ids, bg, paths, displays, n, kind, reverse):
    static, old, new = paths
    rec, watch, grant, row, correct = frame(ask, client, ids, bg, paths, n, kind)
    logs = {}
    for name in reversed(ROUTES) if reverse else ROUTES:
        page = static if name == "static" else old if name == "old" else new
        log = read(client, page, name == "recheck")
        expected = correct
        if name == "static":
            expected = correct + "\n" if correct else ""
        elif not correct or name == "old" and kind not in ("clean", "existing"):
            expected = r.MARKER
        require(
            r.content(log) == expected,
            f"Unexpected {name} for {kind} ({len(r.content(log))} vs {len(expected)})",
        )
        logs[name] = log
    lanes = {}
    before = r.content(rec["baseline"])
    for name in LANES:
        at = millis()
        after = r.content(logs["bulk" if name == "plain" else name])
        if name == "static":
            after = after.removesuffix("\n")
        lanes[name] = {
            "at": at,
            "send": None,
            "choice": offer(watch, before, after, name, at),
        }
    quote = show(displays, lanes, client, grant, row)
    repair = restored = reset = None
    if kind in FAULTS:
        repair = r.control(ask, client, "probe", case=FAULTS[kind][1])
        if kind == "overlap":
            reset = e.post(
                ask, client, lists=[[ids[0]]], denied=False, prior=bg["rows"][0]["code"]
            )
        restored = read(client, new)
        require(
            r.content(restored) == oracle(ids, bg, n, "clean", rec["current"]),
            "Repair failed",
        )
    return {
        **rec,
        "n": n,
        "kind": kind,
        "reverse": reverse,
        "observed": logs,
        "lanes": lanes,
        "quote": quote,
        "repair": repair,
        "reset": reset,
        "restored": restored,
    }


def wait_for(at):
    duration = at - millis()
    require(0 < duration < 13000, "Window missed")
    time.sleep(duration / 1000)


def sprint(ask, client, ids, bg, paths, displays, name):
    rec, watch, grant, row, correct = frame(ask, client, ids, bg, paths, 151, "clean")
    wait_for(row["end"] * 1000 - 1100)
    page = paths[ROUTES.index(name)]
    log = read(client, page)
    now = millis()
    after = r.content(log).removesuffix("\n")
    require(after == correct, "Late page changed")
    lane = {
        "at": now,
        "choice": offer(watch, r.content(rec["baseline"]), after, name, now),
        "send": None,
    }
    quote = show(displays, {"screen": lane}, client, grant, row)
    return {**rec, "mode": name, "log": log, "lane": lane, "quote": quote}


def controls(ask, client, ids, bg, paths):
    _static, old, new = paths
    extra = e.post(ask, client, lists=[[ids[0]]], denied=False)
    cfg = approve(ask, client, fixture_rows(bg, 151, extra))
    unprepared = read(client, new)
    prepared = command(ask, client, "build")
    full = read(client, new)
    large = command(ask, client, "oversize")
    rejected = read(client, new)
    restored = command(ask, client, "restore")
    wait_for(extra["rows"][0]["end"] * 1000 + 20)
    retired = read(client, new)
    prior = read(client, old)
    revoke = r.control(ask, client, "probe", case="withdraw")
    withdrawn = read(client, new)
    clear = command(ask, client, "clear")
    renewed = approve(ask, client, bg)
    lost = read(client, new)
    return {
        "extra": extra,
        "cfg": cfg,
        "unprepared": unprepared,
        "prepared": prepared,
        "full": full,
        "large": large,
        "rejected": rejected,
        "restored": restored,
        "retired": retired,
        "prior": prior,
        "revoke": revoke,
        "withdrawn": withdrawn,
        "clear": clear,
        "renewed": renewed,
        "lost": lost,
    }


def measure():
    hashes = sources()
    lens = e.sizes()
    rows = []
    sprints = []
    with (
        patch.object(shop, "router", router),
        shop.shop() as (ask, versions, client, setup),
    ):
        ids = setup["ids"]
        paths = pages(ask, client)
        off = read(client, paths[2])
        bg = e.post(ask, client, lists=e.allocation(ids, lens), denied=False)
        print("ready", flush=True)
        with patch.object(run, "MODES", LANES), run.desktops() as displays:
            for case in cases():
                row = compare(ask, client, ids, bg, paths, displays, *case)
                rows.append(row)
                print(
                    *case,
                    [row["observed"][k]["us"] // 1000 for k in ROUTES],
                    [k for k, v in row["lanes"].items() if v["ms"] >= 500],
                    flush=True,
                )
        with patch.object(run, "MODES", ("screen",)), run.desktops() as displays:
            for mode in SPRINT:
                row = sprint(ask, client, ids, bg, paths, displays, mode)
                sprints.append(row)
                print(mode, row["log"]["us"], row["lane"]["ms"], flush=True)
        checks = controls(ask, client, ids, bg, paths)
        require(hashes == sources(), "Source drift")
        return {
            "writer": "islands",
            "versions": versions,
            "sources": hashes,
            "setup": setup,
            "pages": [asdict(p) for p in paths],
            "off": off,
            "background": bg,
            "rows": rows,
            "sprints": sprints,
            "controls": checks,
            "requests": client.count,
            "orders": ask("orders")["count"],
        }


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())

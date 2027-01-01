"""Five matched local desktops, one real coupon, restarted readers and synthetic guests."""

import multiprocessing
import shutil
import sqlite3
from contextlib import closing
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import lantern_turn as u

from . import lantern_duet_run as d
from .lantern_duet_run import e, millis, r, require, run, shop, t, x

PLAN = "research/lantern-turn-plan.ko.md"
PHP = "optional/lantern_turn.php"
MODES = ("targets", "static", "manual", "html", "json")
STAGES = ("enroll", "quiet", "final", "repeat")
S2, S0, P2, P0 = ("same", 2), ("same", 0), ("pool", 2), ("pool", 0)
AB = (("AB", 200000),)
RANK = (*AB, ("AA", 200000))
CASES = (
    ("mix2", S2, P2, "first", AB),
    ("mix3", S2, P2, "first", (("ABB", 303000),)),
    ("limit3", P2, P0, "first", (("AAA", 300000),)),
    ("limit4", S2, S0, "first", (("BBBB", 396800),)),
    ("both3", S2, P0, "first", (("AAB", 300000),)),
    ("both4", S2, P0, "first", (("ABBB", 396800),)),
    ("rank2", S0, P0, "better", RANK),
    ("rank3", S2, P2, "better", (("ABB", 303000), ("BBB", 303000))),
    ("rankcap", S2, S0, "better", (("AAA", 300000), ("BBB", 303000))),
    ("rank4", P2, P0, "better", (("ABBB", 396800), ("AAAA", 406800))),
    ("unmoved", S2, S2, "first", AB),
    ("worse", P0, S0, "better", RANK),
    ("already", S0, P0, "first", RANK),
    ("still", S2, P2, "first", (("AAB", 300000),)),
    ("irrelevant", P2, P0, "first", AB),
    ("withdraw", S2, P2, "first", AB),
    ("during", S2, P2, "first", AB),
    ("race", S2, P2, "first", AB),
)


def sources():
    return d.sources() | {
        s: e.sha(s)
        for s in (PLAN, PHP, "tools/lantern_turn.py", "optional/lantern_turn_run.py")
    }


def router(dest, source):
    route = d.router(dest, source)
    shutil.copyfile(
        d.prior.lab.ROOT / PHP,
        dest / "wordpress/wp-content/mu-plugins/lantern_turn.php",
    )
    return route


def control(ask, client, op, code=None):
    args = {"op": op}
    if code:
        args["code"] = code
    if op == "bind":
        args["mode"] = "both"
    ask("versions", turn=args)
    log = shop.store.read(client.metrics.with_name("turn.json"))
    require(log["op"] == op and log["code"] == code, "Wrong control")
    return log


def safety(ask, client, pages):
    create = d.issue(ask, client, "create", scope="same", limit=2)
    code = create["code"]
    before = d.issue(ask, client, "expand", code=code)
    checks = []
    for op in ("bind", "restrict", "restore", "drop"):
        command = control(ask, client, op, None if op == "drop" else code)
        reads = [r.read(client, pg) for pg in pages[1:]]
        checks.append({"command": command, "reads": reads})
    return {"create": create, "before": before, "checks": checks}


def order_for(pos):
    offset = 0 if CASES[pos][0] == "race" else pos % len(MODES)
    order = list(MODES[offset:] + MODES[:offset])
    i, j = order.index("static"), order.index("manual")
    if i > j:
        order[i], order[j] = order[j], order[i]
    return order


def choices(table):
    return tuple(t.Basket((s.count("A"), s.count("B")), limit) for s, limit in table)


def worker(pipe, path, grant, initial):
    """No references, session handles or future seller actions enter this process."""

    def ask(*args):
        pipe.send(args)
        return pipe.recv()

    def permitted(value):
        require(value == grant, "Changed grant")
        return ask("consent")

    cfg = {"clock": millis, "permitted": permitted, "fetch": lambda p: ask("fetch", p)}
    start = millis()
    with closing(sqlite3.connect(path)) as db:
        if initial:
            u.enroll(db, grant, **cfg)
            status, value = "enrolled", None
        else:
            status, value = u.wake(
                db, grant, read_cart=lambda lines, c: ask("cart", lines, c), **cfg
            )
        [row] = db.execute("SELECT baseline IS NOT NULL,used,last,state FROM ranked")
    pipe.send(
        (
            "done",
            {
                "start": start,
                "finish": millis(),
                "state": list(row),
                "status": status,
                "candidate": value,
            },
        )
    )
    pipe.close()


def restarted(path, grant, stage, respond, processes):
    ctx = multiprocessing.get_context("spawn")
    pipe, other = ctx.Pipe()
    proc = ctx.Process(target=worker, args=(other, path, grant, stage == "enroll"))
    proc.start()
    other.close()
    try:
        require(proc.pid not in processes, "Process reused")
        processes.add(proc.pid)
        while pipe.poll(12):
            action, *args = pipe.recv()
            if action == "done":
                proc.join(3)
                require(proc.exitcode == 0, "Reader did not exit")
                return args[0]
            pipe.send(respond(action, *args))
        raise RuntimeError("Reader timed out")
    finally:
        pipe.close()
        if proc.is_alive():
            proc.terminate()
            proc.join()
        proc.close()


def page_index(k):
    if k in ("manual", "static"):
        return 0
    return 2 if k == "json" else 1


def trial(ask, client, ids, pages, displays, seen, processes, pos):
    kind, (scope, limit), rule, event, table = CASES[pos]
    create = d.issue(ask, client, "create", scope=scope, limit=limit)
    code = create["code"]

    def op(action):
        return d.issue(ask, client, action, code=code)

    def publish(current):
        html = t.render(t.terms(current, "html"), "html", public=True)
        return x.command(ask, client, "static", html=html)

    before = op("expand")
    bind = control(ask, client, "bind", code)
    static = publish(before)
    start = millis()
    options = d.watches(ids, start)
    baskets = choices(table)
    lines = [b.lines(d.agent.Plan(pages[0], options, False, 1)) for b in baskets]
    order = order_for(pos)

    def reference():
        return [d.guest(client, seen, v, options, create)[1] for v in lines]

    def phase(k, stage):
        page = pages[page_index(k)]
        plan = d.agent.Plan(page, options, k == "json", 1)
        req = t.Request(plan, "json" if k == "json" else "html", baskets)
        grant = u.Grant(req, "targets" if k == "targets" else event, 2)
        log = {"reads": [], "carts": [], "consent": []}

        def respond(action, *args):
            require(stage != "repeat", "Replay performed I/O")
            if action == "consent":
                allowed = stage != "final" or (
                    kind != "withdraw" and not (kind == "during" and log["carts"])
                )
                log["consent"].append(allowed)
                return allowed
            if action == "fetch":
                [path] = args
                require(page.path() == path and len(log["reads"]) < 2, "Out of scope")
                entry = r.read(client, page)
                log["reads"].append(entry)
                data = deepcopy(entry["data"])
                raw = data["content"]["rendered"]
                require(raw.endswith("\n"), "Missing WordPress newline")
                data["content"]["rendered"] = raw[:-1]
                return page.merchant, path, True, data
            require(
                action == "cart" and stage == "final" and not log["carts"], "Extra cart"
            )
            basket, c = args
            require(basket in lines and c == code.lower(), "Not approved")
            result, bill = d.guest(client, seen, basket, options, create)
            log["carts"].append(bill)
            if kind == "race":
                log["revert"] = op("change")
            return result

        path = Path(folder) / (k + ".sqlite")
        return log | restarted(path, grant, stage, respond, processes)

    with TemporaryDirectory() as folder:
        baseline = {k: phase(k, "enroll") for k in order}
        initial = reference()
        interruption = []
        if kind == "both4":
            interruption.append(control(ask, client, "restrict", code))
        quiet = {k: phase(k, "quiet") for k in order}
        if kind == "both4":
            interruption.append(control(ask, client, "restore", code))
        updates = []
        if scope != rule[0]:
            updates.append(op("change"))
        if limit != rule[1]:
            updates.append(control(ask, client, "limit", code))
        after = op("audit")
        truth = reference()
        restored = []
        arms = {}
        for k in order:
            if kind == "race" and k in ("html", "json"):
                restored.append(op("change"))
            if k == "manual":
                edit = publish(after)
            arms[k] = phase(k, "final")
        final = reference() if kind == "race" else []
        sku, total, without = next(
            (
                (t.caption(v), a["after"]["totals"][3], a["before"]["totals"][3])
                for v, a, b in zip(lines, truth, baskets, strict=True)
                if a["after"] and a["after"]["totals"][3] <= b.ceiling
            ),
            (None, None, None),
        )

        def badge(c, n):
            return (
                f"{run.SKU}   ·   {c}",
                f"배송 포함  쿠폰 없이 {without:,}원  ·  적용 {n:,}원",
            )

        with patch.object(run, "TARGET", total), patch.object(run, "badge", badge):
            lanes = d.show(displays, arms, sku, create, total, without)
        closed = millis()
        repeat = {k: phase(k, "repeat") for k in order}
        drop = control(ask, client, "drop")

    print(
        pos + 1,
        kind,
        [(k, arms[k]["status"], lanes[k]["ms"]) for k in order],
        flush=True,
    )
    return {
        "kind": kind,
        "event": event,
        "order": order,
        "create": create,
        "before": before,
        "bind": bind,
        "static": static,
        "start": start,
        "baseline": baseline,
        "initial": initial,
        "interruption": interruption,
        "quiet": quiet,
        "updates": updates,
        "after": after,
        "truth": truth,
        "edit": edit,
        "restored": restored,
        "arms": arms,
        "final": final,
        "lanes": lanes,
        "closed": closed,
        "repeat": repeat,
        "drop": drop,
    }


def measure():
    hashes = sources()
    with (
        patch.object(shop, "router", router),
        shop.shop() as (ask, versions, client, setup),
        patch.object(run, "MODES", MODES),
        patch.object(d, "MODES", MODES),
        run.desktops() as displays,
    ):
        ids = setup["ids"]
        pages = x.pages(ask, client)
        data, log = shop.s.fetch(client, shop.s.path(ids[50:52]))
        pairs = [[w["id"], w["sku"]] for w in data]
        require(
            pairs == [[ids[j], f"TEA-{j + 1}"] for j in range(50, 52)],
            "Wrong public catalog",
        )
        probe = safety(ask, client, pages)
        seen, processes = set(), set()
        rows = [
            trial(ask, client, ids, pages, displays, seen, processes, i)
            for i in range(len(CASES))
        ]
        require(hashes == sources(), "Source drift")
        return {
            "writer": "turn",
            "versions": versions,
            "setup": setup,
            "sources": hashes,
            "pages": [asdict(p) for p in pages],
            "catalog": {**log, "pairs": pairs},
            "probe": probe,
            "requests": client.count,
            "guests": len(seen),
            "processes": len(processes),
            "orders": ask("orders")["count"],
            "rows": rows,
        }


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())

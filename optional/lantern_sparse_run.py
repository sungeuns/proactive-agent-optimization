"""Measure direct, whole-store, single-row, bounded and reconciled change detection."""

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from tools import lantern_sparse as gate

from . import lantern_flare_run as store
from .lantern_flare_repeat_run import foil
from .lantern_flare_run import b, d, e, guard, millis, prior, r, require, s, shop

dependencies = store.sources
MODES = tuple(f"{fmt}_{path}" for path in gate.PATHS for fmt in ("html", "json"))
PHP = "optional/lantern_sparse.php"
# + open, - restore, x open but hook message is withheld, b unrelated toggle.
CASES = {
    "normal": ("", "+"),
    "hidden": ("b", "+b"),
    "overflow": ("b", "+bb"),
    "silent": ("", "x"),
    "partial": ("b", "xb"),
    "reset": ("b", "+"),
    "missing": ("b", "+"),
    "stale": ("b", "+"),
    "short": ("", "+-"),
    "quiet": ("", ""),
    "unchanged": ("-", "-"),
    "other": ("b", "bb"),
    "noisy": ("b", "bbb"),
    "revoked": ("b", "+"),
}


def sources():
    return dependencies() | {
        n: e.sha(n)
        for n in (
            PHP,
            "research/lantern-sparse-plan.ko.md",
            "tools/lantern_sparse.py",
            "optional/lantern_sparse_run.py",
            "optional/lantern_flare_repeat_run.py",
        )
    }


def router(dest, source):
    path = s.router(dest, source)
    shutil.copyfile(
        s.lab.lab.ROOT / PHP,
        dest / "wordpress/wp-content/mu-plugins/lantern_sparse.php",
    )
    return path


def command(ask, client, op):
    if op != "edit":
        ask("versions", sparse=op)
    row = shop.store.read(client.metrics.with_name("sparse.json"))
    require(row["op"] == op, "Wrong sparse operation")
    return row


def trial(ask, client, ids, pages, displays, seen, i, kind, folder):
    before = s.control(ask, client, "create", limit=2, members=s.CATALOG, seconds=30)
    code = before["code"]
    start = millis()
    watches = s.watches(ids, start, s.DESC, guard.PRICE)
    lines = s.lines(ids, 51, 52)
    source = before

    def reference():
        return d.guest(client, seen, lines, watches, source)[1]

    earlier = reference()

    log0 = command(ask, client, "init")
    hook = gate.Publisher("demo", "one")
    scan = gate.Publisher("demo", "one")
    state = dict(log0["state"])
    initial = hook.issue(log0["finish"])
    copies = {}

    def phase(key, register):
        fmt, path = key.split("_", 1)
        page = pages[1 if fmt == "html" else 2]
        owner = b.Grant(d.agent.Plan(page, watches, fmt == "json", 1), fmt, "first", 5)
        rec = {"start": millis(), "checks": [], "reads": []}

        def fetch(route):
            require(route == page.path(), "Unbound page")
            data = r.read(client, page)
            rec["reads"].append(data)
            return s.raw(data, page)

        def consent(grant):
            require(owner == grant, "User mismatch")
            rec["checks"].append(millis())
            return register or permitted

        def quote(basket, c):
            require(
                basket == lines and c == code.lower() and "cart" not in rec,
                "Wrong cart",
            )
            reply, rec["cart"] = d.guest(client, seen, lines, watches, source)
            return reply

        params = {"permitted": consent, "clock": millis, "fetch": fetch}
        with closing(sqlite3.connect(Path(folder) / f"{key}.db")) as db:
            if register:
                gate.save(db, "tea", None, initial)
                b.enroll(db, owner, **params)
                status, candidate = "enrolled", None
            else:
                baseline = gate.load(db, "tea")
                card = scan if path == "scan" else hook
                raw = card.issue(stamp).render(fmt)
                if step == 2 and kind == "stale":
                    raw = copies[key]
                if step == 2 and kind == "missing":
                    raw = None
                if path == "page" or not permitted:
                    raw = None
                copies[key] = rec["notice"] = raw
                decision = gate.choose(
                    path,
                    "tea",
                    baseline,
                    raw,
                    fmt,
                    now=stamp,  # shared arrival time, before rotating the cart readers
                    permitted=permitted,
                )
                rec["reason"] = decision.reason
                if decision.check:
                    status, candidate = b.wake(db, owner, read_cart=quote, **params)
                    if status == "ready":
                        rec["receipt"] = None
                        previous = client.count, len(rec["checks"])
                        rec["repeat"], other = b.wake(
                            db, owner, read_cart=quote, **params
                        )
                        require(
                            other is None
                            and (client.count, len(rec["checks"])) == previous,
                            "Repeated alert",
                        )
                else:
                    status, candidate = "idle", None
                if decision.next_card and status in ("idle", "unchanged", "ready"):
                    gate.save(db, "tea", baseline, decision.next_card)
        rec.update(status=status, candidate=candidate, finish=millis())
        return rec

    shift = i % len(MODES)
    order = MODES[shift:] + MODES[:shift]
    baseline = {key: phase(key, True) for key in order}

    rounds = []
    for step, marks in enumerate(CASES[kind], 1):
        permitted = not (kind == "revoked" and step == 2)
        entry = {"start": millis(), "writes": []}
        for mark in marks:
            edit = probe = None
            if mark == "b":
                log = command(ask, client, "flip")
            else:
                old = source["limit"]
                source = edit = s.control(
                    ask,
                    client,
                    "edit",
                    limit=2 if mark == "-" else 0,
                    members=s.CATALOG,
                    code=code,
                )
                log = command(ask, client, "edit")
                if old != source["limit"]:
                    probe = reference()
            for event in log["events"]:
                if event["changed"] and mark != "x":
                    alias = event["key"]
                    hook.changed(alias)
                    scan.changed(alias)
                    state[alias] = event["limit"]
            entry["writes"].append({"log": log, "edit": edit, "probe": probe})
        if step == 2 and kind == "reset":
            hook, scan = gate.Publisher("demo", "two"), gate.Publisher("demo", "two")
        report = entry["report"] = command(ask, client, "scan")
        for alias in ("tea", "other"):
            if report["state"][alias] != state[alias]:
                scan.changed(alias)
                state[alias] = report["state"][alias]
        if step == 2 and kind == "stale":
            prior.wait(rounds[0]["finish"] + 2100)
        stamp = entry["stamp"] = millis()
        arms = entry["arms"] = {k: phase(k, False) for k in order}
        decisions = {key: arms[key]["candidate"] for key in MODES}
        entry["lanes"] = entry["closed"] = None
        if any(decisions.values()):

            def closed(entry=entry):
                entry["closed"] = millis()

            with patch.object(prior, "MODES", MODES):
                entry["lanes"] = prior.show(displays, decisions, source, closed)
            require(entry["closed"] - source["finish"] < 10000, "Late display")
        entry["finish"] = millis()
        rounds.append(entry)
    drop = s.control(ask, client, "drop")
    require(drop["finish"] < before["end"] * 1000, "Coupon expired")
    print(
        kind,
        [k for k, v in decisions.items() if v],
        entry["finish"] - start,
        flush=True,
    )
    return {
        "kind": kind,
        "before": before,
        "start": start,
        "earlier": earlier,
        "init": log0,
        "baseline": baseline,
        "rounds": rounds,
        "drop": drop,
    }


def measure():
    with (
        patch.object(store, "sources", sources),
        patch.object(store, "router", router),
        patch.object(store, "command", lambda *_: "Sparse observer"),
        patch.object(store, "MODES", MODES),
        patch.object(store, "CASES", CASES),
        patch.object(store, "trial", trial),
        patch.object(d, "check_foil", foil),
    ):
        return dict(store.measure(), writer="sparse")


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())

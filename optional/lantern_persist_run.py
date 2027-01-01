"""Local MQTT process crashes followed by real coupon reads, carts and desktop samples."""

import sqlite3
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from tools import lantern_persist as gate

from . import lantern_flare_run as store
from .lantern_flare_repeat_run import foil
from .lantern_flare_run import b, d, e, guard, millis, prior, r, require, s
from .lantern_persist_lab import CASES, transport

dependencies = store.sources
MODES = tuple(f"{fmt}_{path}" for path in gate.PATHS for fmt in ("html", "json"))


def sources():
    return dependencies() | {
        name: e.sha(name)
        for name in (
            "research/lantern-persist-plan.ko.md",
            "tools/lantern_persist.py",
            "tools/mqtt_watch.py",
            "optional/mqtt_lab.py",
            "optional/lantern_flare_repeat_run.py",
            "optional/lantern_persist_lab.py",
            "optional/lantern_persist_rx.py",
            "optional/lantern_persist_run.py",
        )
    }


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
            return register or kind != "revoked"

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
                b.enroll(db, owner, **params)
                status, candidate = "enrolled", None
            else:
                box = gate.Inbox(db, path)
                restart = wire["second"]
                wake = rec["wake"] = box.pending(
                    permitted=kind != "revoked",
                    resumed=restart is not None,
                    session=bool(restart and restart[key]["session"]),
                )
                if wake is not None:
                    status, candidate = b.wake(db, owner, read_cart=quote, **params)
                    if status == "ready":
                        box.close()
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
                    elif status == "unchanged" and wake:
                        box.checked(wake)
                else:
                    status, candidate = "idle", None
                require(
                    box.pending(permitted=kind != "revoked") is None, "Leftover wake"
                )
        rec.update(status=status, candidate=candidate, finish=millis())
        return rec

    shift = i % len(MODES)
    order = MODES[shift:] + MODES[:shift]
    baseline = {key: phase(key, True) for key in order}

    edits, probes = [], []

    def change(limit):
        nonlocal source
        source = s.control(
            ask, client, "edit", limit=limit, members=s.CATALOG, code=code
        )
        edits.append(source)

    wire = transport(kind, order, folder, change, lambda: probes.append(reference()))
    arms = {key: phase(key, False) for key in order}
    decisions = {key: arms[key]["candidate"] for key in order}
    lanes, closed = None, None
    if any(decisions.values()):

        def close():
            nonlocal closed
            closed = millis()

        with patch.object(prior, "MODES", MODES):
            lanes = prior.show(displays, decisions, source, close)
        require(closed - edits[0]["finish"] < 10000, "Late close")
    drop = s.control(ask, client, "drop")
    require(drop["finish"] < before["end"] * 1000, "Expired coupon")
    print(
        kind,
        [k for k, v in decisions.items() if v],
        closed - edits[0]["finish"] if closed else None,
        flush=True,
    )
    return {
        "kind": kind,
        "before": before,
        "start": start,
        "earlier": earlier,
        "baseline": baseline,
        "edits": edits,
        "probes": probes,
        "wire": wire,
        "arms": arms,
        "lanes": lanes,
        "closed": closed,
        "drop": drop,
    }


def measure():
    with (
        patch.object(store, "sources", sources),
        patch.object(store, "router", s.router),
        patch.object(store, "command", lambda *_: "MQTT 5 + WooCommerce"),
        patch.object(store, "MODES", MODES),
        patch.object(store, "CASES", CASES),
        patch.object(store, "trial", trial),
        patch.object(d, "check_foil", foil),
    ):
        return dict(store.measure(), writer="persist")


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())

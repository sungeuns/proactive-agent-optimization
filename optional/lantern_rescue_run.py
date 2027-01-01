"""Local paired WooCommerce trial. The host controls dispatch and transport loss."""

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from tools import lantern_rescue as gate

from . import lantern_flare_run as store
from .lantern_flare_repeat_run import foil
from .lantern_flare_run import b, d, e, guard, millis, prior, r, require, s, shop

PHP = "optional/lantern_rescue.php"
PLAN = "research/lantern-rescue-plan.ko.md"
MODES = tuple(f"{fmt}_{path}" for path in gate.PATHS for fmt in ("html", "json"))
# First open, advertised check, immediate signal, receipt acknowledged, channel up at retry
CASES = {
    "surprise": (1, None, False, False, True),
    "early": (1, 2, False, False, False),
    "lostack": (1, 1, True, False, True),
    "gap": (2, 2, False, False, False),
    "stale": (2, 2, False, False, True),
    "unscheduled": (2, None, False, False, False),
    "delayed": (3, 2, False, False, False),
    "normal": (3, None, True, True, True),
    "drift": (3, 4, False, False, True),
    "end": (4, 4, False, False, False),
    "rescue": (4, 4, False, False, True),
    "late": (4, 2, True, True, True),
    "cancel": (None, 2, False, False, False),
    "revoked": (2, 2, True, True, True),
}

dependencies = store.sources


def sources():
    return dependencies() | {
        name: e.sha(name)
        for name in (
            PLAN,
            PHP,
            "tools/lantern_rescue.py",
            "optional/lantern_rescue_run.py",
            "optional/lantern_flare_repeat_run.py",
        )
    }


def router(dest, source):
    path = s.router(dest, source)
    shutil.copyfile(
        s.lab.lab.ROOT / PHP,
        dest / "wordpress/wp-content/mu-plugins/lantern_rescue.php",
    )
    return path


def command(ask, client, op, **kwargs):
    ask("versions", rescue={"op": op, **kwargs})
    return log(client)


def log(client):
    return shop.store.read(client.metrics.with_name("rescue.json"))


def read(client, page, advised):
    if not advised:
        return r.read(client, page)
    send = client.send

    def header(method, route, fields):
        require(
            method == "GET" and route == page.path() and not fields,
            "Unexpected request",
        )
        return send(method, route, {"X-OW-Advice": "1"})

    with patch.object(client, "send", header):
        return r.read(client, page)


def trial(ask, client, ids, pages, displays, seen, i, kind, folder):
    opening, advice, delivered, ack, up = CASES[kind]
    before = s.control(ask, client, "create", limit=2, members=s.CATALOG, seconds=30)
    code = before["code"]
    origin = millis() + 3000

    def due(n):
        return origin + (n - 1) * 6000 + 1200

    plan = command(ask, client, "plan", code=code, at=due(advice) if advice else None)
    start = millis()
    watches = s.watches(ids, start, s.DESC, guard.PRICE)
    lines = s.lines(ids, 51, 52)
    source = before

    def reference():
        return d.guest(client, seen, lines, watches, source)[1]

    earlier = reference()

    def phase(key, tick):
        fmt, path = key.split("_", 1)
        page = pages[1 if fmt == "html" else 2]
        owner = b.Grant(d.agent.Plan(page, watches, fmt == "json", 1), fmt, "first", 5)
        hint = None
        rec = {"start": millis(), "checks": [], "reads": []}

        def fetch(route):
            require(route == page.path(), "Unbound page")
            nonlocal hint
            data = read(client, page, tick is None and path in gate.HINT)
            rec["reads"].append(data)
            response = s.raw(data, page)
            if tick is None:
                obj = response[-1]["content"]
                obj["rendered"], hint = gate.separate(obj["rendered"], fmt)
            return response

        def consent(grant):
            require(owner == grant, "User mismatch")
            rec["checks"].append(millis())
            return not tick or tick["permitted"]

        def quote(basket, c):
            require(
                basket == lines and c == code.lower() and "cart" not in rec,
                "Wrong cart",
            )
            reply, rec["cart"] = d.guest(client, seen, lines, watches, source)
            return reply

        params = {"permitted": consent, "clock": millis, "fetch": fetch}
        with closing(sqlite3.connect(Path(folder) / f"{key}.db")) as db:
            if tick is None:
                b.enroll(db, owner, **params)
                rec["timer"] = gate.enroll(
                    db,
                    path,
                    now=millis(),
                    until=min(watches[0].until, before["end"] * 1000),
                    fixed=due(3),
                    advice=hint,
                )
                status, candidate = "enrolled", None
            else:
                wake = gate.claim(db, path, **tick)
                require(not gate.claim(db, path, **tick), "Duplicate wake")
                if wake:
                    status, candidate = b.wake(db, owner, read_cart=quote, **params)
                    if status == "ready":
                        gate.stop(db)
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
        rec.update(status=status, candidate=candidate, finish=millis())
        return rec

    shift = i % len(MODES)
    order = MODES[shift:] + MODES[:shift]
    baseline = {key: phase(key, None) for key in order}
    require(millis() < origin, "Enrollment overran lead time")
    rounds = []
    pending = None
    for step in range(1, 6):
        target = due(step) - 1200
        prior.wait(target)
        entry = {
            "start": millis(),
            "edit": None,
            "signal": None,
            "probe": None,
            "worker": None,
        }
        opened = step == opening
        if opened or (opening and step == opening + 1):
            ask(
                "versions",
                blend={
                    "op": "edit",
                    "code": code,
                    "limit": 0 if opened else 2,
                    "members": s.CATALOG,
                },
                rescue={"op": "edit", "ack": ack},
            )
            source = entry["edit"] = shop.store.read(
                client.metrics.with_name("blend.json")
            )
            signal = entry["signal"] = log(client)
            if opened:
                require(signal["open"], "No expansion")
                pending = signal["job"]
                entry["probe"] = reference()
        recovered = False
        if pending and not (kind == "stale" and opened):
            prior.wait(target + 920)
            worker = entry["worker"] = command(ask, client, "retry", code=code, up=up)
            require(worker["job"] == pending, "Wrong retry")
            pending = None
            recovered = worker["events"][0]["status"] == "delivered"
        prior.wait(target + 1200)
        direct = (opened and delivered) or (
            kind == "stale" and step == 3 and rounds[1]["signal"]["open"]
        )
        tick = entry["tick"] = {
            "now": millis(),
            "direct": direct,
            "replay": recovered,
            "permitted": not (kind == "revoked" and step >= 2),
        }
        arms = entry["arms"] = {key: phase(key, tick) for key in order}
        decisions = {key: arms[key]["candidate"] for key in MODES}
        entry["lanes"] = None
        entry["closed"] = None
        if any(decisions.values()):

            def closed(entry=entry):
                entry["closed"] = millis()

            with patch.object(prior, "MODES", MODES):
                entry["lanes"] = prior.show(displays, decisions, source, closed)
        entry["finish"] = millis()
        rounds.append(entry)
        print(
            kind,
            step,
            tick,
            [k for k, v in decisions.items() if v],
            entry["finish"] - target,
            flush=True,
        )
    drop = s.control(ask, client, "drop")
    require(drop["finish"] < before["end"] * 1000, "Coupon ended early")
    return {
        "kind": kind,
        "before": before,
        "plan": plan,
        "start": start,
        "earlier": earlier,
        "baseline": baseline,
        "origin": origin,
        "rounds": rounds,
        "drop": drop,
    }


def measure():
    # Reuse the same private setup, desktop pool and cleanup as Flare.
    with (
        patch.object(store, "sources", sources),
        patch.object(store, "router", router),
        patch.object(store, "command", lambda *_: "Local retry job study"),
        patch.object(store, "MODES", MODES),
        patch.object(store, "CASES", CASES),
        patch.object(store, "trial", trial),
        patch.object(d, "check_foil", foil),
    ):
        return dict(store.measure(), writer="rescue")


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())

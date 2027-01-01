"""Native WooCommerce checkout block through two guest handoffs. No orders."""

import base64
import json
import os
import sqlite3
import subprocess
from contextlib import closing, contextmanager
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import lantern_desk_run as desk
from . import lantern_desk_shop as t
from . import lantern_pledge_run as previous
from . import lantern_porch_shop as p
from .lantern_pledge_run import (
    b,
    d,
    e,
    guard,
    merchant,
    millis,
    r,
    require,
    s,
    scale,
    shop,
    x,
)

MODES = ("html_same", "json_same", "html_copy", "json_copy")
CASES = ("stable", "cap", "rise", "fall", "one", "none", "withdrawn")
SCRIPT = "optional/lantern_porch.cjs"
PLAN = "research/lantern-porch-plan.ko.md"


def sources():
    return desk.sources() | {
        name: e.sha(name)
        for name in (
            PLAN,
            p.PHP,
            SCRIPT,
            "tools/lantern_porch.cjs",
            "optional/lantern_porch_shop.py",
            "optional/lantern_porch_run.py",
        )
    }


@contextmanager
def Browser(client):
    with (
        TemporaryDirectory(
            dir=s.lab.lab.ROOT / "artifacts", prefix="porch-browser-"
        ) as temp,
        subprocess.Popen(
            ["node", s.lab.lab.ROOT / SCRIPT, client.metrics.parent / "wordpress"],
            env=os.environ | {"TMPDIR": temp},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        ) as worker,
    ):
        try:
            version = json.loads(worker.stdout.readline())["version"]

            def check(box, mode, kind):
                data, log = box.page(mode)
                require(
                    log[mode] and not log["copy" if mode == "same" else "same"],
                    "Session binding",
                )
                record = {
                    "html": base64.b64encode(data).decode(),
                    "start": log["start"],
                    "until": box.policy.end * 1000,
                    "expected": box.policy.coupon,
                    "same": mode == "same",
                    "motion": kind == "stable",
                }
                worker.stdin.write(json.dumps(record) + "\n")
                worker.stdin.flush()
                reports = json.loads(worker.stdout.readline())
                return {"page": log, "reports": reports, "browser": version}

            yield check
        finally:
            worker.stdin.close()
            try:
                worker.wait(timeout=25)
            except subprocess.TimeoutExpired:
                worker.kill()
                worker.wait()
        require(worker.returncode == 0, "Browser failure")


def trial(ask, client, ids, pages, displays, seen, index, browser):
    kind = CASES[index]
    shift = index % len(MODES)
    order = MODES[shift:] + MODES[:shift]
    stock = t.control(ask, client, "base")
    before = s.control(ask, client, "create", limit=2, members=s.CATALOG, seconds=30)
    code = before["code"]
    permit = merchant.permit(ask, client, code, True)
    start = millis()
    watches = s.watches(ids, start, s.DESC, guard.PRICE)
    lines = s.lines(ids, 51, 52)

    def reference():
        return d.guest(client, seen, lines, watches, before)[1]

    def edit(n):
        return s.control(ask, client, "edit", limit=n, code=code, members=s.CATALOG)

    carts = {}

    earlier = reference()

    def phase(k, register):
        mode = k.split("_")[0]
        page = pages[1 if mode == "html" else 2]
        owner = b.Grant(
            d.agent.Plan(page, watches, mode == "json", 1), mode, "first", 1
        )
        log = {"start": millis(), "checks": [], "reads": []}

        def fetch(route):
            require(page.path() == route, "Unexpected page")
            data = r.read(client, page)
            log["reads"].append(data)
            return s.raw(data, page)

        def consent(g):
            require(owner == g, "Wrong grant")
            log["checks"].append(millis())
            return True

        def quote(basket, c):
            require(
                not register
                and basket == lines
                and c == code.lower()
                and k not in carts,
                "Unexpected cart",
            )
            box = carts[k] = p.Basket(client, owner, lines, after)

            reply, log["cart"], log["receipt"] = box.initial(seen, None)
            return reply

        def run():
            params = {"permitted": consent, "clock": millis, "fetch": fetch}
            with closing(sqlite3.connect(Path(folder) / f"{k}.db")) as db:
                if register:
                    b.enroll(db, owner, **params)
                    return "enrolled", None
                return b.wake(db, owner, read_cart=quote, **params)

        status, candidate = run()
        require(
            status == ("enrolled" if register else "ready"),
            "Missing registration or opportunity",
        )
        log.update(status=status, candidate=candidate, finish=millis())
        if not register:
            prev = client.count, len(log["checks"])
            log["repeat"], item = run()
            require(
                item is None and (client.count, len(log["checks"])) == prev,
                "Repeated opportunity",
            )
        return log

    with TemporaryDirectory() as folder:
        baseline = {k: phase(k, True) for k in order}
        after = edit(0)
        arms = {k: phase(k, False) for k in order}

    closed = None

    def on_close():
        nonlocal closed
        require(closed is None, "Repeated panel")
        closed = millis()

    with patch.object(previous, "MODES", MODES):
        lanes = previous.show(
            displays, {k: arms[k]["candidate"] for k in MODES}, after, on_close
        )

    restore = edit(2) if kind == "cap" else None
    changed = t.control(
        ask, client, kind if kind in ("rise", "fall", "one", "none") else "read"
    )
    opened = {}
    control = []
    if kind != "withdrawn":
        for k in order:
            opened[k] = browser(carts[k], k.split("_")[1], kind)
        for k in order:
            desk.read(carts[k], control, "cart")
    else:
        opened = {k: {"withdrawn": millis()} for k in order}
    check = t.control(ask, client, "read")
    reset = t.control(ask, client, "base")
    revoke = merchant.permit(ask, client, code, False)
    drop = s.control(ask, client, "drop")
    print(
        kind,
        [
            (
                k,
                lanes[k]["ms"],
                [
                    (r["verdict"], r["trace"]["first"], r["trace"]["details"])
                    for r in opened[k].get("reports", [])
                ],
            )
            for k in order
        ],
        flush=True,
    )
    return {
        "kind": kind,
        "stock": stock,
        "before": before,
        "permit": permit,
        "start": start,
        "earlier": earlier,
        "baseline": baseline,
        "after": after,
        "arms": arms,
        "lanes": lanes,
        "closed": closed,
        "restore": restore,
        "changed": changed,
        "opened": opened,
        "control": control,
        "check": check,
        "reset": reset,
        "revoke": revoke,
        "drop": drop,
    }


def measure():
    hashes = sources()
    with (
        patch.object(shop, "router", p.router),
        shop.shop() as (ask, versions, client, setup),
        patch.object(d.run, "MODES", MODES),
        d.run.desktops() as displays,
        Browser(client) as browser,
    ):
        ids = setup["ids"]
        pages = x.pages(ask, client)
        vary = s.control(ask, client, "vary")
        catalog = scale.catalog(client, ids)
        ask("versions", porch="prepare")
        seen = set()
        rows = [
            trial(ask, client, ids, pages, displays, seen, i, browser)
            for i in range(len(CASES))
        ]
        require(hashes == sources(), "Source drift")
        return {
            "writer": "porch",
            "sources": hashes,
            "versions": versions,
            "setup": setup,
            "pages": [asdict(p) for p in pages],
            "vary": vary,
            "catalog": catalog,
            "rows": rows,
            "guests": len(seen),
            "requests": client.count + sum(len(row["control"]) for row in rows),
            "orders": ask("orders")["count"],
        }


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())

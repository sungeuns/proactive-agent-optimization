"""Does an opt-in bit identifying temporary holds improve an early alert?"""

import argparse
import json
import secrets
import subprocess
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require, unique

from . import lantern_refresh as r

d, t, lt = r.d, r.t, r.lt
OUT = d.OUT.with_name("lantern-reason.json")
PLAN = "research/lantern-reason-plan.ko.md"
PIN = "b84f6ece070c03704356ea196a9114e0fc14dbc5c23daca818e46da320badf3c"
MODES = ("prior", "fresh", "filter", "skip")
EVENTS = (
    "single",
    "used",
    "pending",
    "before",
    "after",
    "correct",
    "spent",
    "converted",
)
PENDING = ("pending", "before", "after", "converted")
HOOK = (
    t.HOOK.replace("$role==='timing'", "$role==='reason'")
    .replace("lantern_timing.php", "lantern_reason.php")
    .replace("ow_time_fixture($input)", "ow_reason($input)")
)


def sources():
    return r.sources() | {
        p: d.sha(p)
        for p in (
            PLAN,
            "examples/lantern/reason.php",
            "optional/lantern_reason.php",
            "tools/lantern_reason.cjs",
            "optional/lantern_refresh.py",
        )
    }


def permission(cfg):
    return {"label": lt.LABEL, "coupon_id": cfg["coupon_id"], "publish": True}


def read(ask, cfg, opt):
    check = secrets.token_hex(16)
    uri = lt.WEB + check
    raw = ask(
        "reason", op="read", uri=uri, config=cfg, timing=t.consent(cfg), reason=opt
    )
    require(
        raw["status"] == 200
        and raw["cache"] == "private, no-store"
        and raw["body"]["check"] == check
    )
    response = {
        "url": lt.a.b.HOST + uri,
        "check": check,
        "status": 200,
        "body": raw["body"],
    }
    lt.safe_body(response)
    env = {"response": response, "header": raw["header"], "reason": raw["reason"]}
    header = json.loads(env["header"], object_pairs_hook=unique)
    value = None
    if env["reason"] is not None:
        fact = json.loads(env["reason"], object_pairs_hook=unique)
        require(
            set(fact) == {"held", "check"}
            and fact["check"] == check
            and type(fact["held"]) is bool
            and header["last"] is True
        )
        value = fact["held"]
    ok = json.loads(
        subprocess.check_output(
            ["node", "tools/lantern_reason.cjs"],
            input=json.dumps({"envelope": env, "label": lt.LABEL}),
            text=True,
            cwd=d.ROOT,
            timeout=6,
        )
    )
    require(ok is (value is False))
    return env, {
        "last": header["last"],
        "held": value,
        "bytes": len(env["reason"] or ""),
        "pass": ok,
    }


def trial(ctx, event, db):
    ask, cfg, items, show, pool = ctx
    start = int(time.time())
    t.start(ask, 1 if event == "single" else 2, start + 14)

    def change(n):
        require(ask("reason", op="set", used=n) == {"used": n})

    def release():
        require(t.request(ask, "release", index=0)["held"] == 0)

    if event in PENDING:
        require(t.request(ask, "hold", index=0)["ok"])
    elif event != "single":
        change(1)
    grants = {k: lt.grant(items, start + 16) for k in MODES}
    permissions = {
        k: {
            "start": start,
            "at": start + 13,
            "watch": g["watch"],
            "delivered": False,
            "earlyGlobal": True,
        }
        for k, g in grants.items()
    }
    first, a = read(ask, cfg, permission(cfg))
    rows = [
        {"grant": grants[k], "permission": permissions[k], "first": first}
        for k in MODES
    ]
    choices = r.fresh(rows)
    require(all(v["state"] == "verify" for v in choices))
    todo = {
        k: v for k, v in zip(MODES, choices, strict=True) if k != "skip" or a["pass"]
    }

    def quote(k):
        return lt.quote(ask, cfg, grants[k], first["response"], todo[k], "anonymous")

    receipts = dict(zip(todo, pool.map(quote, todo), strict=True))
    last, b = read(ask, cfg, permission(cfg))
    entries = {
        k: {
            "grant": grants[k],
            "permission": permissions[k],
            "first": first,
            "receipt": receipts[k],
            "last": last,
        }
        for k in todo
    }
    pending = r.fresh(list(entries.values()))
    require(all(v["state"] == "matched" for v in pending))
    lt.rk.save(db, {"entries": entries, "initial": pending[0]})
    if event in ("before", "converted"):
        release()
        if event == "converted":
            change(1)
    time.sleep(0.35)
    restore = lt.rk.read(db)
    latest, c = read(ask, cfg, permission(cfg))
    active = [k for k in MODES[1:] if k in restore["entries"]]
    res = r.fresh([restore["entries"][k] | {"last": latest} for k in active])
    matches = dict(zip(active, res, strict=True))
    matches["prior"] = restore["initial"]
    if event == "after":
        release()
    elif event == "correct":
        change(0)
    elif event == "spent":
        change(2)
    shown = {}
    for k, result in matches.items():
        if result["state"] != "matched" or (k in ("filter", "skip") and not c["pass"]):
            continue
        require(result["until"] * 1000 - r.ms() > 1150)
        shown[k] = [result["sku"], result["total"]]
    ref = pool.submit(lt.a.b.guest, ask, items[0]["id"])
    count = pool.submit(t.request, ask, "count")
    sent = r.ms()
    duration = show(shown)
    done = r.ms()
    require(all(done < 1000 * matches[k]["until"] for k in shown))
    real = lt.rc.project(ref.result(), r.SKU)
    totals = count.result()
    if event == "pending":
        release()
    return {
        "event": event,
        "read": [a, b, c],
        "carts": list(todo),
        "shown": shown,
        "visible": duration,
        "reference": real,
        "count": totals,
        "ms": done - sent,
        "elapsed": done - start * 1000,
    }


def measure():
    from .lantern_panel import panels

    with (
        patch.object(t, "HOOK", t.HOOK + HOOK),
        t.shop() as (ask, cfg, items),
        panels(MODES) as show,
        r.ThreadPoolExecutor(6) as pool,
        tempfile.TemporaryDirectory() as tmp,
    ):
        t.start(ask, 1, int(time.time()) + 30)
        approved = permission(cfg)
        controls = [
            read(ask, cfg, v)[1]
            for v in (
                None,
                approved | {"publish": False},
                approved | {"label": "DIFFERENT"},
                approved | {"coupon_id": 0},
                approved,
            )
        ]
        log = {
            "sources": sources(),
            "versions": ask("versions"),
            "control": controls,
            "trials": [],
        }
        for event in EVENTS:
            print(event, flush=True)
            x = trial((ask, cfg, items, show, pool), event, Path(tmp) / "watch.sqlite")
            print(x["read"][2], list(x["shown"]), x["reference"], flush=True)
            log["trials"].append(x)
        log.update(ask("lantern", op="orders"))
    return log


def expected(held, active=True):
    return {
        "last": active,
        "held": held,
        "pass": held is False,
        "bytes": 0
        if held is None
        else len(json.dumps({"check": "x" * 32, "held": held}, separators=(",", ":"))),
    }


def check(data):
    require(
        set(data) == {"sources", "versions", "orders", "control", "trials"}
        and data["sources"] == sources()
        and type(data["orders"]) is int
        and data["orders"] == 0
    )
    require(
        data["versions"]["wordpress"] == "7.2"
        and data["versions"]["woocommerce"] == "11.4.1"
    )
    require(data["control"] == [expected(None)] * 4 + [expected(False)])
    require([row["event"] for row in data["trials"]] == list(EVENTS))
    scores = {k: {"hit": 0, "wrong": 0, "missed": 0, "carts": 0} for k in MODES}
    for x in data["trials"]:
        require(
            set(x)
            == {
                "event",
                "read",
                "carts",
                "shown",
                "visible",
                "reference",
                "count",
                "ms",
                "elapsed",
            }
        )
        event = x["event"]
        pending = event in PENDING
        a = expected(pending)
        b = (
            expected(None, False)
            if event == "before"
            else expected(pending and event != "converted")
        )
        require(
            x["read"] == [a, a, b]
            and all(
                type(v["pass"]) is bool
                and type(v["last"]) is bool
                and (v["held"] is None or type(v["held"]) is bool)
                for v in x["read"]
            )
        )
        require(x["carts"] == list(MODES[:3] if pending else MODES))
        require(
            type(x["elapsed"]) is int
            and type(x["ms"]) is int
            and 500 <= x["ms"] < x["elapsed"] < 13000
        )
        counts = {
            "limit": 1 if event == "single" else 2,
            "held": int(event == "pending"),
            "used": 2 if event == "spent" else int(event in ("used", "converted")),
        }
        require(
            x["count"] == counts
            and x["reference"] == (None if event == "spent" else [10000, 0, 94200])
        )
        valid = counts["limit"] - counts["used"] - counts["held"] == 1 and x[
            "reference"
        ] == [10000, 0, 94200]
        visible = [
            k
            for k in x["carts"]
            if k == "prior" or (b["last"] and (k == "fresh" or b["pass"]))
        ]
        require(
            x["shown"] == {k: [r.SKU, 94200] for k in visible}
            and set(x["visible"]) == set(MODES)
        )
        for k, v in scores.items():
            duration = x["visible"][k]
            require(
                type(duration) is int
                and (500 <= duration <= x["ms"] if k in visible else duration == 0)
            )
            v["carts"] += int(k in x["carts"])
            v["hit"] += int(k in visible and valid)
            v["wrong"] += int(k in visible and not valid)
            v["missed"] += int(k not in visible and valid)
    return scores


def load():
    require(d.sha(OUT) == PIN)
    log = d.read(OUT)
    check(log)
    return log


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", action="store_true")
    args = p.parse_args()
    print(check(measure() if args.measure else load()))

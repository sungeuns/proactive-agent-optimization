"""Should WooCommerce changes veto an early display or trigger a fresh read?"""

import argparse
import json
import subprocess
import time
from unittest.mock import patch

from tools.sale_times import require

from . import lantern_check as c
from . import lantern_reason as h

t, r, d, lt = c.t, c.r, c.d, c.lt
OUT = d.OUT.with_name("lantern-cue.json")
PLAN = "research/lantern-cue-plan.ko.md"
PIN = "0061e98f52ddfc5b598c976e99206999d9df825521ff5d747b4c681da40f8ad0"
MODES = ("veto", "coupon", "product", "success", "pending", "always")
EVENTS = c.EVENTS + ("pending", "shipping", "loss")
HOOK = (
    t.HOOK.replace("$role==='timing'", "$role==='trigger'")
    .replace("lantern_timing.php", "lantern_cue.php")
    .replace("ow_time_fixture($input)", "ow_cue($input)")
)


def sources():
    return (
        c.sources()
        | h.sources()
        | {
            p: d.sha(p)
            for p in (
                PLAN,
                "optional/lantern_cue.php",
                "optional/lantern_reason.py",
                "optional/lantern_check.py",
            )
        }
    )


def choose(signals, held, active):
    if not active:
        return []
    coupon = any(x in ("up", "down", "meta", "update") for x in signals)
    product = coupon or "product" in signals
    success = product or "held" in signals
    return [
        k
        for k, read in zip(
            MODES,
            (False, coupon, product, success, success or held is not False, True),
            strict=True,
        )
        if read
    ]


def shipping(ask, amount):
    require(
        ask("terms", cost=15000, threshold=amount, before_coupon=False)["minimum"]
        == amount
    )


def scoped(row):
    scope = {
        "watch": row["grant"]["watch"],
        "label": lt.LABEL,
        "id": 25,
        "independent": True,
    }
    out = subprocess.check_output(
        ["node", "tools/lantern_focus.cjs"],
        cwd=d.ROOT,
        input=json.dumps({"row": row, "scope": scope}),
        text=True,
        timeout=6,
    )
    return json.loads(out)


def trial(ctx, event, modes):
    ask, cfg, items, pool, show = ctx
    end = c.setup(ask, "release" if event == "pending" else event)
    start = int(time.time())
    first, _ = c.cold(ask, cfg)
    rows = []
    for _ in modes:
        grant = lt.grant(items, start + 18)
        perm = {
            "watch": grant["watch"],
            "earlyGlobal": True,
            "start": start,
            "at": start + 15,
            "delivered": False,
        }
        rows.append({"grant": grant, "permission": perm, "first": first})
    choices = r.fresh(rows)

    def one(i):
        return lt.quote(
            ask, cfg, rows[i]["grant"], first["response"], choices[i], "anonymous"
        )

    jobs = [pool.submit(one, i) for i in range(len(rows))]
    for row, job in zip(rows, jobs, strict=True):
        row["receipt"] = job.result()
    last, why = h.read(ask, cfg, h.permission(cfg))
    require(why["held"] is not None and why["last"])
    for row in rows:
        row["last"] = last
    require(all(x["state"] == "matched" and x["total"] == 94200 for x in r.fresh(rows)))
    if end:
        require(time.time() < end + 1)
    source = []
    if event == "lapse":
        time.sleep(max(0, end + 1.03 - time.time()))
    elif event == "cancel":
        for row in rows:
            row["grant"]["authorized"] = False
    elif event == "shipping":
        shipping(ask, 95000)
    elif event not in ("steady", "late", "pending"):
        reply = ask(
            "trigger", op="change", event="increment" if event == "loss" else event
        )
        source = reply["hooks"] + reply["extra"]
    signals = [] if event == "loss" else source
    reads = choose(signals, why["held"], rows[0]["grant"]["authorized"])
    if "focus" in modes and "always" in reads:
        reads.append("focus")
    updated = None
    if reads:
        updated, _ = c.cold(ask, cfg)
        for mode, row in zip(modes, rows, strict=True):
            if mode in reads:
                row["last"] = updated or {"response": {"status": 404}, "header": None}
    verdicts = r.fresh(rows)
    if "focus" in modes:
        verdicts[-1] = scoped(rows[-1])
    if "coupon" in reads:
        verdicts[0] = {"state": "hold"}
    if event == "late":
        c.change(ask, "release")
    shown = {}
    for mode, x in zip(modes, verdicts, strict=True):
        if x["state"] == "matched":
            require(x["until"] * 1000 - r.ms() > 1050)
            shown[mode] = [x["sku"], x["total"]]
    check = pool.submit(lt.a.b.guest, ask, 25)
    count = pool.submit(t.request, ask, "count")
    begin = r.ms()
    visible = show(shown)
    done = r.ms()
    require(all(done < 1000 * x["until"] for x in verdicts if x["state"] == "matched"))
    reference = lt.rc.project(check.result(), r.SKU)
    totals = count.result()
    if event in ("hold", "lapse", "pending"):
        require(t.request(ask, "release", index=0)["held"] == 0)
    if event == "shipping":
        shipping(ask, 94200)
    if event in ("price", "other"):
        pid = 25 if event == "price" else 24
        require(ask("update", id=pid, price=lt.a.PRICES[pid - 20]) == {"id": pid})
    public = None
    if updated:
        body = updated["response"]["body"]
        public = [
            body["rows"][4][3],
            body["rows"][5][3:],
            25 in body["targets"],
            body["rows"] == last["response"]["body"]["rows"],
        ]
    return {
        "event": event,
        "held": why["held"],
        "source": source,
        "signals": signals,
        "reads": reads,
        "shown": list(shown),
        "visible": visible,
        "duration": done - begin,
        "count": totals,
        "reference": reference,
        "public": public,
        "decisions": [x["state"] for x in verdicts],
    }


def focus_sources():
    return sources() | {
        p: d.sha(p)
        for p in ("research/lantern-focus-plan.ko.md", "tools/lantern_focus.cjs")
    }


def measure(focus=True):
    modes = MODES + ("focus",) if focus else MODES
    from .lantern_panel import panels

    with (
        patch.object(t, "HOOK", t.HOOK + h.HOOK + HOOK + c.HOOK),
        t.shop() as (ask, cfg, items),
        panels(modes) as show,
        r.ThreadPoolExecutor(6) as pool,
    ):
        t.start(ask, 1, int(time.time()) + 60)
        probe = ask("trigger", op="change", event="probe")
        require(probe == {"ok": [True, False], "observed": ["held"]})
        require(t.request(ask, "release", index=0)["held"] == 0)
        data = {
            "versions": ask("versions"),
            "sources": focus_sources() if focus else sources(),
            "probe": probe,
            "trials": [],
        }
        for event in EVENTS:
            print(event, flush=True)
            row = trial((ask, cfg, items, pool, show), event, modes)
            data["trials"].append(row)
            print(
                row["source"],
                row["reference"],
                row["public"],
                row["decisions"],
                flush=True,
            )
        data.update(ask("lantern", op="orders"))
        return data


FOCUS = OUT.with_name("lantern-focus.json")
FOCUS_PIN = "014164b18089cab0f347fa3f395d967e367f245f8d4c03ca22b7f60abfb48484"


def validate(x, modes):
    event = x["event"]
    require(
        set(x)
        == {
            "event",
            "held",
            "source",
            "signals",
            "reads",
            "shown",
            "visible",
            "duration",
            "count",
            "reference",
            "public",
            "decisions",
        }
    )
    observed = {
        "same": ["update"],
        "release": ["meta"],
        "converted": ["meta", "up"],
        "increment": ["up"],
        "decrement": ["down"],
        "hold": ["held"],
        "corrected": ["meta", "update"],
        "spent": ["meta", "update"],
        "exclude": ["meta", "update"],
        "price": ["product"],
        "loss": ["up"],
    }.get(event, [])
    require(
        x["source"] == observed
        and x["signals"] == ([] if event == "loss" else observed)
    )
    held = event in (*c.PENDING, "pending")
    require(x["held"] is held)
    qty = (
        0
        if event in ("release", "lapse", "corrected", "decrement", "late", "pending")
        else (2 if event in ("spent", "increment", "loss") else 1)
    )
    require(
        x["count"]
        == {"limit": 2, "used": qty, "held": int(event in ("hold", "pending"))}
        and all(type(v) is int for v in x["count"].values())
    )
    shipping = 15000 if event == "shipping" else 0
    cost = 114200 if event == "price" else 104200
    inactive = qty == 2 or event == "hold"
    valid = not inactive and event != "exclude"
    expected = [10000, shipping, cost - 10000 + shipping] if valid else None
    require(
        x["reference"] == expected and all(type(n) is int for n in x["reference"] or [])
    )
    public = (
        None
        if inactive or event == "cancel"
        else [
            114200 if event == "other" else 103400,
            [cost, shipping],
            event != "exclude",
            event not in ("price", "other", "shipping"),
        ]
    )
    require(json.dumps(x["public"]) == json.dumps(public))
    read = choose(x["signals"], held, event != "cancel")
    if "focus" in modes and read:
        read.append("focus")
    require(x["reads"] == read and set(x["visible"]) == set(modes))
    require(type(x["duration"]) is int and 500 <= x["duration"] < 5000)
    require(len(x["decisions"]) == len(modes))
    for k, result in zip(modes, x["decisions"], strict=True):
        state = "matched"
        if event == "cancel" or (k == "veto" and "coupon" in read):
            state = "hold"
        elif k in read:
            if (
                not valid
                or cost != 104200
                or shipping
                or (event == "other" and k != "focus")
            ):
                state = "hold"
            elif event in ("release", "lapse", "corrected", "decrement"):
                state = "later"
        length = x["visible"][k]
        require(
            state == result
            and type(length) is int
            and (500 <= length <= x["duration"] if state == "matched" else length == 0)
        )
    require(x["shown"] == [k for k in modes if x["visible"][k]])


def check(data, focus=False):
    modes = MODES + ("focus",) if focus else MODES
    require(
        set(data) == {"sources", "versions", "orders", "trials", "probe"}
        and data["sources"] == (focus_sources() if focus else sources())
    )
    require(
        type(data["orders"]) is int
        and data["orders"] == 0
        and data["versions"]["wordpress"] == "7.2"
        and data["versions"]["woocommerce"] == "11.4.1"
    )
    require(
        data["probe"] == {"ok": [True, False], "observed": ["held"]}
        and all(type(v) is bool for v in data["probe"]["ok"])
    )
    rows = data["trials"]
    require(tuple(x["event"] for x in rows) == EVENTS)
    for x in rows:
        validate(x, modes)
    return {
        k: {
            "hits": sum(k in x["shown"] and c.eligible(x) for x in rows),
            "wrong": sum(k in x["shown"] and not c.eligible(x) for x in rows),
            "reads": sum(k in x["reads"] for x in rows),
        }
        for k in modes
    }


def load(focus=False):
    path = FOCUS if focus else OUT
    require(d.sha(path) == (FOCUS_PIN if focus else PIN))
    data = d.read(path)
    check(data, focus)
    return data


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", action="store_true")
    args = p.parse_args()
    print("initial", check(load()))
    print("repeat", check(measure() if args.measure else load(True), True))

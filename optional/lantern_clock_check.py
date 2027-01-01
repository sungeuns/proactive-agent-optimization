"""Clock a final decision in a persistent local Node host. No notifications."""

import json
import select
import subprocess
import time
from contextlib import contextmanager

from tools.sale_times import require, unique

from . import lantern_check as c

d, t, lt = c.d, c.t, c.lt
PLAN = "research/lantern-clock-check-plan.ko.md"
OUT = d.OUT.with_name("lantern-clock-check.json")
PIN = "ddd70c8974d3425089a73feeb32fa60cb2c7c0693334f36b1cfbb340d1a9df5a"
EVENTS = ("steady", "before", "after", "delay", "afterDelay", "cancel")
EXTRA = ("same", "converted", "increment", "price")
MODES = ("cold", "reset")
WINDOWS = (10, 25, 50, 100, 250, 500)


def sources():
    return c.sources() | {
        p: d.sha(p)
        for p in (
            PLAN,
            "research/lantern-check-repeat-plan.ko.md",
            "tools/lantern_check.cjs",
            "optional/lantern_clock_check.cjs",
        )
    }


@contextmanager
def host():
    with subprocess.Popen(
        ["node", "optional/lantern_clock_check.cjs"],
        cwd=d.ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as proc:

        def exchange(payload):
            proc.stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode())
            proc.stdin.flush()
            require(select.select([proc.stdout], [], [], 6)[0])
            line = proc.stdout.readline(8192)
            require(line.endswith(b"\n"))
            return json.loads(line, object_pairs_hook=unique)

        try:
            yield exchange
            proc.stdin.close()
            require(proc.wait(timeout=5) == 0)
        finally:
            if proc.poll() is None:
                proc.kill()


def cases(events=EVENTS):
    for i in range(4):
        for size in (1, 12) if i % 2 == 0 else (12, 1):
            for idx, event in enumerate(events):
                for mode in MODES if (idx + i) % 2 == 0 else MODES[::-1]:
                    yield i, size, event, mode


def trial(ctx, i, size, event, mode):
    ask, config, items, pipes, pool, exchange = ctx
    cfg = config if size == 12 else config | {"items": {"25": c.r.SKU}}
    c.change(ask, "hold")
    start = int(time.time())
    first, _ = c.cold(ask, cfg)
    grant = lt.grant(items, start + 17)
    permission = {
        "watch": grant["watch"],
        "start": start,
        "at": start + 12,
        "earlyGlobal": True,
        "delivered": False,
    }
    choice = lt.worker("select", grant=grant, first=first["response"])
    receipt = lt.quote(ask, cfg, grant, first["response"], choice, "anonymous")
    require(receipt["cart"]["total"] == 94200)
    if mode == "reset":
        worker = c.Pair(ask, cfg, "reset", pipes, pool)
        last, boot = worker.before, worker.startup
    else:
        last, boot = c.cold(ask, cfg)
    if event == "before":
        c.change(ask, "release")
    tag = exchange(
        {
            "grant": grant,
            "permission": permission,
            "first": first,
            "receipt": receipt,
            "last": last,
        }
    )
    code = tag["check"]
    require(tag["url"] == lt.a.b.HOST + lt.WEB + code)
    if mode == "reset":
        env, us = worker.finish(check=code)
    else:
        begin = c.tick()
        env = c.unpack(code, c.fetch(ask, cfg, "cold", code)["reply"], size)
        us = c.tick() - begin
    hooks = []
    if event in ("after", "afterDelay") or event in EXTRA:
        hooks = c.change(ask, event if event in EXTRA else "release")["hooks"]
    if event in ("delay", "afterDelay"):
        time.sleep(0.300)
    answer = exchange({"env": env, "revoked": event == "cancel", "hooks": hooks})
    counter = pool.submit(t.request, ask, "count")
    cart = lt.rc.project(lt.a.b.guest(ask, 25), c.r.SKU)
    counts = counter.result()
    if event not in ("before", "after", "afterDelay", "converted"):
        c.change(ask, "release")
    if event in ("increment", "converted"):
        require(c.change(ask, "corrected")["hooks"])
    if event == "price":
        require(ask("update", id=25, price=104200) == {"id": 25})
    return dict(
        hooks=hooks,
        round=i,
        size=size,
        event=event,
        mode=mode,
        bootUs=boot,
        readUs=us,
        last=json.loads(env["header"])["last"],
        count=counts,
        cart=cart,
        **answer,
    )


def measure():
    data = {"sources": sources(), "trials": []}
    with (
        c.store() as (ask, cfg, items, pipes),
        c.r.ThreadPoolExecutor(4) as pool,
        host() as exchange,
    ):
        data["versions"] = ask("versions")
        t.start(ask, 2, int(time.time()) + 1200)
        for case in (*cases(), *cases(EXTRA)):
            row = trial((ask, cfg, items, pipes, pool, exchange), *case)
            data["trials"].append(row)
            print(
                *case,
                row["readUs"],
                row["elapsedUs"],
                row["base"],
                row["state"],
                flush=True,
            )
        data.update(ask("lantern", op="orders"))
    return data


PILOT = OUT.with_name("lantern-clock-check-pilot.json")
PILOT_PIN = "b4d5a62f675349a5fa26a29b4d07b039f3b6d5485484741238dec56de0dfa7f7"


def originals():
    # Keep the source identities of the completed pilot, before the extra
    # action comparison and the tighter monotonic deadline.
    files = sources()
    del files["research/lantern-check-repeat-plan.ko.md"]
    files["tools/lantern_check.cjs"] = (
        "967314f2b958a2671ba43a056b45886cfa4486f9cca2764a22606887c16f5697"
    )
    files["optional/lantern_clock_check.cjs"] = (
        "e27b5511d0acaa0467d74414c9d3332fa7d16ac8ed09f47ddeefa2b7b137fae0"
    )
    return files


def allowed(row):
    n = row["count"]
    return (
        row["event"] != "cancel"
        and n["limit"] - n["used"] - n["held"] == 1
        and row["cart"] == [10000, 0, 94200]
    )


def evaluate(group, key="state", window=None):
    hits = wrong = missed = 0
    for row in group:
        matched = row[key] == "matched"
        if window is not None:
            require(window in WINDOWS and key in ("base", "signal"))
            matched = matched and row["elapsedUs"] < window * 1000
        eligible = allowed(row)
        hits += int(matched and eligible)
        wrong += int(matched and not eligible)
        missed += int(eligible and not matched)
    return {"hits": hits, "wrong": wrong, "missed": missed}


def validate(row, pilot):
    event = row["event"]
    fields = {
        "event",
        "mode",
        "size",
        "round",
        "bootUs",
        "readUs",
        "elapsedUs",
        "cart",
        "count",
        "state",
        "base",
        "last",
    }
    if not pilot:
        fields.update({"hooks", "quiet", "signal"})
    require(
        set(row) == fields and type(row["round"]) is int and type(row["size"]) is int
    )
    require(row["last"] is (event != "before"))
    require(
        all(type(row[k]) is int and 0 < row[k] < 5000000 for k in ("bootUs", "readUs"))
    )
    count = {
        "limit": 2,
        "used": int(event in ("converted", "increment")),
        "held": int(event not in ("before", "after", "afterDelay", "converted")),
    }
    require(
        row["count"] == count and all(type(n) is int for n in row["count"].values())
    )
    cart = (
        None
        if event == "increment"
        else [10000, 0, 104200 if event == "price" else 94200]
    )
    require(row["cart"] == cart and all(type(n) is int for n in row["cart"] or []))
    base = {"before": "later", "cancel": "hold"}.get(event, "matched")
    elapsed = row["elapsedUs"]
    if event == "cancel":
        require(elapsed is None)
        result = "hold"
    else:
        require(type(elapsed) is int and row["readUs"] <= elapsed < 5000000)
        if event in ("delay", "afterDelay"):
            require(elapsed >= row["readUs"] + 300000)
        result = base if elapsed < 250000 else "hold"
    require(row["base"] == base and row["state"] == result)
    if not pilot:
        signals = {
            "after": ["meta"],
            "afterDelay": ["meta"],
            "same": ["update"],
            "converted": ["meta", "up"],
            "increment": ["up"],
        }.get(event, [])
        require(row["hooks"] == signals)
        require(row["quiet"] == ("hold" if signals else result))
        require(row["signal"] == ("hold" if signals else base))


def check(log, pilot=False):
    require(
        set(log) == {"sources", "versions", "trials", "orders"}
        and log["sources"] == (originals() if pilot else sources())
    )
    require(
        type(log["orders"]) is int
        and log["orders"] == 0
        and log["versions"]["wordpress"] == "7.2"
        and log["versions"]["woocommerce"] == "11.4.1"
    )
    expected = list(cases()) + ([] if pilot else list(cases(EXTRA)))
    require(
        [(r["round"], r["size"], r["event"], r["mode"]) for r in log["trials"]]
        == expected
    )
    for row in log["trials"]:
        validate(row, pilot)
    keys = ("base", "state") if pilot else ("base", "state", "signal", "quiet")
    return {
        name: {
            k: evaluate([row for row in log["trials"] if row["event"] in events], k)
            for k in keys
        }
        for name, events in (("main", EVENTS), ("extra", EXTRA))
        if name == "main" or not pilot
    }


def load(pilot=False):
    path = PILOT if pilot else OUT
    require(d.sha(path) == (PILOT_PIN if pilot else PIN))
    log = d.read(path)
    check(log, pilot)
    return log


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    print("pilot", check(load(True), True))
    print("repeat", check(measure() if args.measure else load()))

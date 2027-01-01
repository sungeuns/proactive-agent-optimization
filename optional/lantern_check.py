"""Compare actual action triggers with a late read in disposable coupon stores."""

import argparse
import json
import os
import secrets
import select
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require, unique

from . import lantern_refresh as r

d, t, lt = r.d, r.t, r.lt
runtime = lt.a.b.runtime
ORDER = ("prior", "update", "expanded", "warm", "reset", "cold")
WORKERS = ORDER[3:]
EVENTS = (
    "steady",
    "same",
    "release",
    "lapse",
    "converted",
    "increment",
    "decrement",
    "hold",
    "corrected",
    "spent",
    "exclude",
    "price",
    "other",
    "cancel",
    "late",
)
PENDING = ("release", "lapse", "converted", "late")
PLAN = "research/lantern-check-plan.ko.md"
OUT = d.OUT.with_name("lantern-check.json")
PIN = "11afe43662b1317aa565b372aaa90af26cec81746f48742015ebc9e049375e00"
HOOK = (
    t.HOOK.replace("$role==='timing'", "$role==='revisit'")
    .replace("lantern_timing.php", "lantern_check.php")
    .replace("ow_time_fixture($input)", "ow_check_trial($input)")
)


def sources():
    return r.sources() | {
        p: d.sha(p)
        for p in (
            PLAN,
            "optional/lantern_refresh.py",
            "optional/lantern_check.php",
            "examples/lantern/check.php",
            "optional/woo/bootstrap.php",
            "optional/woo/fixture.php",
        )
    }


def tick():
    return time.perf_counter_ns() // 1000


@contextmanager
def store():
    dest = []
    original = runtime.unpack

    def install(path):
        original(path)
        dest.append(path)

    with (
        patch.object(runtime, "unpack", install),
        patch.object(t, "HOOK", t.HOOK + HOOK),
        t.shop() as (ask, cfg, items),
        ExitStack() as stack,
    ):
        (root,) = dest
        require(
            root == root.resolve()
            and root.parent == Path("/tmp")
            and root.name.startswith("ow-wc-")
        )
        pipes = {}
        for mode in ("warm", "reset"):
            for suffix in ("ready", "next"):
                path = root / (mode + "." + suffix)
                os.mkfifo(path, 0o600)
                fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
                stack.callback(os.close, fd)
                pipes[mode, suffix] = fd
        require(items[0]["id"] == 25 and cfg["items"]["25"] == r.SKU)
        yield ask, cfg, items, pipes


def fetch(ask, cfg, mode, code):
    return ask(
        "revisit",
        op="read",
        uri=lt.WEB + code,
        mode=mode,
        config=cfg,
        timing=t.consent(cfg),
    )


def unpack(code, reply, size):
    if reply is None:
        return None
    require(set(reply) == {"body", "header"})
    b = reply["body"]
    sig = json.loads(reply["header"], object_pairs_hook=unique)
    require(
        b["check"] == code == sig["check"]
        and b["read"] == sig["read"]
        and b["label"] == sig["label"] == lt.LABEL
    )
    require(len(b["rows"]) == size and type(sig["last"]) is bool)
    require(
        not any(
            bad in json.dumps(reply).lower()
            for bad in (
                "save10",
                "@",
                "email",
                "postcode",
                "usage",
                "coupon_id",
                "budget",
            )
        )
    )
    return {
        "response": {
            "url": lt.a.b.HOST + lt.WEB + code,
            "check": code,
            "status": 200,
            "body": b,
        },
        "header": reply["header"],
    }


def cold(ask, cfg):
    code = secrets.token_hex(16)
    start = tick()
    reply = fetch(ask, cfg, "cold", code)["reply"]
    return unpack(code, reply, len(cfg["items"])), tick() - start


class Pair:
    """One warmed request, then one same-process late read or stop."""

    def __init__(self, ask, cfg, mode, pipes, pool):
        self.mode = mode
        self.fd = pipes[mode, "next"]
        self.size = len(cfg["items"])
        code = secrets.token_hex(16)
        start = tick()
        self.future = pool.submit(fetch, ask, cfg, mode, code)
        reader = pipes[mode, "ready"]
        if not select.select([reader], [], [], 6)[0]:
            self.future.result(timeout=6)
            raise RuntimeError("No prepared store response")
        raw = os.read(reader, 4096)
        require(raw.endswith(b"\n"))
        self.before = unpack(code, json.loads(raw, object_pairs_hook=unique), self.size)
        self.startup = tick() - start

    def finish(self, stop=False, *, check=None):
        code = "stop" if stop else (secrets.token_hex(16) if check is None else check)
        if not stop:
            require(
                type(code) is str
                and len(code) == 32
                and set(code) <= set("0123456789abcdef")
            )
        start = tick()
        marker = (code + "\n").encode()
        require(os.write(self.fd, marker) == len(marker))
        result = self.future.result(timeout=9)
        if stop:
            require(result == {"stopped": True})
            return None, 0
        return unpack(code, result["reply"], self.size), tick() - start


def change(ask, event):
    return ask("revisit", op="change", event=event)


def setup(ask, event):
    t.start(ask, 2, int(time.time()) + 140)
    if event == "lapse":
        end = change(ask, "minute")["expires"]
        require(58 <= end - time.time() <= 61)
        time.sleep(max(0, end - 2.1 - time.time()))
        return end
    change(ask, "hold" if event in PENDING else "increment")
    return None


def summary(env):
    if env is None:
        return None
    body = env["response"]["body"]
    return [
        json.loads(env["header"])["last"],
        25 in body["targets"],
        body["rows"][0][3],
    ]


def triggered(hooks):
    return (["update"] if "update" in hooks else []) + (["expanded"] if hooks else [])


def trial(ctx, shop, event):
    ask, cfg, items, pipes, show, pool = ctx
    end = setup(ask, event)
    start = int(time.time())
    original, _ = cold(ask, cfg)
    require(summary(original) == [True, True, 104200])
    rows = []
    for _ in ORDER:
        g = lt.grant(items, start + 18)
        p = {
            "watch": g["watch"],
            "start": start,
            "at": start + 15,
            "earlyGlobal": True,
            "delivered": False,
        }
        rows.append({"grant": g, "permission": p, "first": original})
    choices = r.fresh(rows)
    require(all(c["state"] == "verify" for c in choices))

    def quote(i):
        return lt.quote(
            ask, cfg, rows[i]["grant"], original["response"], choices[i], "anonymous"
        )

    jobs = [pool.submit(quote, i) for i in range(len(rows))]
    for row, job in zip(rows, jobs, strict=True):
        row["receipt"] = job.result()
    order = WORKERS if shop == 1 else WORKERS[::-1]
    workers = {}
    for mode in order:
        if mode == "cold":
            before, boot = cold(ask, cfg)
        else:
            workers[mode] = Pair(ask, cfg, mode, pipes, pool)
    for key, row in zip(ORDER, rows, strict=True):
        row["last"] = workers[key].before if key in workers else before
    prev = r.fresh(rows)
    require(all(a["state"] == "matched" and a["total"] == 94200 for a in prev))
    require(not end or time.time() < end + 1)
    hooks = []
    pending = tick()
    if event == "lapse":
        time.sleep(max(0, end + 1.03 - time.time()))
    elif event == "cancel":
        for row in rows:
            row["grant"]["authorized"] = False
    elif event not in ("steady", "late"):
        hooks = change(ask, event)["hooks"]
    elapsed = tick() - pending
    reads = [] if event == "cancel" else triggered(hooks) + list(WORKERS)
    observations = {}
    times = {}
    for mode in order:
        if mode == "cold":
            if mode in reads:
                observations[mode], times[mode] = cold(ask, cfg)
        else:
            env, delay = workers[mode].finish(stop=mode not in reads)
            if mode in reads:
                observations[mode] = env
                times[mode] = delay
    for mode, row in zip(ORDER, rows, strict=True):
        if mode in reads:
            env = observations[mode if mode in WORKERS else "cold"]
            row["last"] = env or {"response": {"status": 404}, "header": None}
    choices = r.fresh(rows)
    if event == "late":
        require(change(ask, "release")["hooks"] == ["meta"])
    shown = {}
    for mode, result in zip(ORDER, choices, strict=True):
        if result["state"] == "matched":
            require(result["until"] * 1000 - r.ms() > 1050)
            shown[mode] = [result["sku"], result["total"]]
    job = pool.submit(lt.a.b.guest, ask, 25)
    counter = pool.submit(t.request, ask, "count")
    sent = r.ms()
    visible = show(shown)
    done = r.ms()
    require(
        all(
            done < result["until"] * 1000
            for result in choices
            if result["state"] == "matched"
        )
    )
    reference = lt.rc.project(job.result(), r.SKU)
    count = counter.result()
    if event in ("hold", "lapse"):
        require(t.request(ask, "release", index=0)["held"] == 0)
    if event in ("price", "other"):
        target = 25 if event == "price" else 24
        require(
            ask("update", id=target, price=lt.a.PRICES[target - 20]) == {"id": target}
        )
    return {
        "shop": shop,
        "event": event,
        "hooks": hooks,
        "reads": reads,
        "count": count,
        "reference": reference,
        "shown": list(shown),
        "visible": visible,
        "ms": done - sent,
        "waitingUs": elapsed,
        "startupUs": {"cold": boot, **{k: v.startup for k, v in workers.items()}},
        "lateUs": times,
        "last": {k: summary(v) for k, v in observations.items()},
        "verdict": {k: v["state"] for k, v in zip(ORDER, choices, strict=True)},
    }


def measure():
    from .lantern_panel import panels

    data = {"sources": sources(), "shops": []}
    with panels(ORDER) as show, r.ThreadPoolExecutor(6) as pool:
        for number in (1, 2):
            with store() as (ask, config, items, pipes):
                cfg = config | {"items": {"25": r.SKU}}
                log = {"versions": ask("versions"), "trials": []}
                for event in EVENTS if number == 1 else EVENTS[::-1]:
                    print(number, event, flush=True)
                    row = trial((ask, cfg, items, pipes, show, pool), number, event)
                    log["trials"].append(row)
                    print(
                        row["hooks"],
                        row["last"],
                        row["reference"],
                        row["shown"],
                        flush=True,
                    )
                log.update(ask("lantern", op="orders"))
                data["shops"].append(log)
    return data


def eligible(row):
    count = row["count"]
    return (
        row["event"] != "cancel"
        and count["limit"] - count["used"] - count["held"] == 1
        and row["reference"] == [10000, 0, 94200]
    )


def validate(row):
    """Reconstruct hook selection and all six display decisions from observed inputs."""
    event = row["event"]
    require(
        set(row)
        == {
            "shop",
            "event",
            "hooks",
            "reads",
            "count",
            "reference",
            "shown",
            "visible",
            "ms",
            "waitingUs",
            "startupUs",
            "lateUs",
            "last",
            "verdict",
        }
    )
    hooks = {
        "same": ["update"],
        "release": ["meta"],
        "converted": ["meta", "up"],
        "increment": ["up"],
        "decrement": ["down"],
        "corrected": ["meta", "update"],
        "spent": ["meta", "update"],
        "exclude": ["meta", "update"],
    }.get(event, [])
    require(row["hooks"] == hooks)
    clear = event in ("release", "lapse", "corrected", "decrement", "late")
    spent = event in ("increment", "spent")
    counts = {
        "limit": 2,
        "used": 0 if clear else (2 if spent else 1),
        "held": int(event == "hold"),
    }
    require(
        row["count"] == counts and all(type(n) is int for n in row["count"].values())
    )
    cart = (
        None
        if spent or event in ("exclude", "hold")
        else [10000, 0, 104200 if event == "price" else 94200]
    )
    require(
        row["reference"] == cart and all(type(n) is int for n in row["reference"] or [])
    )
    modes = () if event == "cancel" else WORKERS
    require(row["reads"] == triggered(hooks) + list(modes))
    for key, keys in (
        ("visible", ORDER),
        ("verdict", ORDER),
        ("startupUs", WORKERS),
        ("lateUs", modes),
        ("last", modes),
    ):
        require(set(row[key]) == set(keys))
    require(type(row["ms"]) is int and 500 <= row["ms"] < 5000)
    require(type(row["waitingUs"]) is int and 0 <= row["waitingUs"] < 5000000)
    for value in (*row["startupUs"].values(), *row["lateUs"].values()):
        require(type(value) is int and 0 < value < 5000000)
    initial = [True, True, 104200]
    fresh = (
        None
        if spent or event == "hold"
        else [
            not clear or event == "late",
            event != "exclude",
            114200 if event == "price" else 104200,
        ]
    )
    for k, obs in row["last"].items():
        if obs is not None:
            require(type(obs) is list and list(map(type, obs)) == [bool, bool, int])
        if k != "warm":
            require(obs == fresh)
    for mode in ORDER:
        obs = initial
        if mode in row["reads"]:
            obs = row["last"][mode if mode in WORKERS else "cold"]
        verdict = "hold"
        if event != "cancel" and obs and obs[1:] == initial[1:]:
            verdict = "matched" if obs[0] else "later"
        require(row["verdict"][mode] == verdict)
        length = row["visible"][mode]
        require(
            type(length) is int
            and (500 <= length <= row["ms"] if verdict == "matched" else length == 0)
        )
    require(row["shown"] == [k for k in ORDER if row["visible"][k]])


def trials(data):
    return [x for shop in data["shops"] for x in shop["trials"]]


def check(data):
    require(
        set(data) == {"sources", "shops"}
        and data["sources"] == sources()
        and len(data["shops"]) == 2
    )
    for n, shop in enumerate(data["shops"], 1):
        require(
            set(shop) == {"versions", "trials", "orders"}
            and shop["versions"]["wordpress"] == "7.2"
            and shop["versions"]["woocommerce"] == "11.4.1"
            and type(shop["orders"]) is int
            and shop["orders"] == 0
        )
        require(
            [row["event"] for row in shop["trials"]]
            == list(EVENTS if n == 1 else EVENTS[::-1])
        )
        for row in shop["trials"]:
            require(type(row["shop"]) is int and row["shop"] == n)
            validate(row)
    rows = trials(data)
    return {
        k: {
            "hit": sum(k in x["shown"] and eligible(x) for x in rows),
            "miss": sum(k not in x["shown"] and eligible(x) for x in rows),
            "wrong": sum(k in x["shown"] and not eligible(x) for x in rows),
            "reads": sum(k in x["reads"] for x in rows),
        }
        for k in ORDER
    }


def load():
    require(d.sha(OUT) == PIN)
    log = d.read(OUT)
    check(log)
    return log


def viewer():
    return {
        "trials": [
            {k: row[k] for k in ("event", "shop", "hooks", "reads", "shown")}
            | {"eligible": eligible(row)}
            for row in trials(load())
        ]
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    print(check(measure() if args.measure else load()))

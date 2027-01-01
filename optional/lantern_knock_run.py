"""Read filtered real edits and starts in a closed lab. Inject transport impairments."""

import heapq
import json
import sys
import tempfile
from unittest.mock import patch

from tools import lantern_knock as clock

from . import lantern_forecast_run as base
from .lantern_forecast_run import (
    MODES,
    SKU,
    display_cart,
    host,
    lab,
    need,
    now,
    parse,
    recorded,
    wait,
    window,
)

LANES = dict(zip(MODES, clock.POLICIES, strict=True))
FORMAT = {k: "plain" if k in ("plain", "json") else "time" for k in MODES}
CASES = {
    "rush": (10, [(300, 2)]),
    "short": (2, []),
    "middle": (6, []),
    "late": (10, []),
    "after_probe": (10, [(3800, 6)]),
    "just_before": (10, [(1000, 4)]),
    "between": (8, [(4000, 5)]),
    "postpone": (6, [(4600, 8)]),
    "later": (6, [(300, 10)]),
    "twice": (10, [(300, 8), (1500, 4)]),
    "again": (10, [(300, 8), (3800, 6)]),
    "lost": (10, [(300, 2)]),
    "delay": (10, [(300, 2)]),
    "copies": (10, [(300, 2)]),
    "cancel": (6, [(300, None)]),
    "over": (6, []),
    "revoke": (6, []),
}
ROUTE = base.ROUTE.replace(
    "if ($role==='agenda_store')",
    "require __DIR__.'/../lantern_knock.php';\nif ($role==='agenda_store')",
)


def sources():
    return base.sources() | {
        name: base.digest((base.ROOT / name).read_bytes())
        for name in (
            "research/lantern-knock-plan.ko.md",
            "tools/lantern_knock.py",
            "optional/lantern_knock.php",
            "optional/lantern_knock_run.py",
        )
    }


def trial(ask, buddy, screens, pool, index, case):
    announced, edits = CASES[case]
    actual = edits[-1][1] if edits else announced
    sale = 97501 if case == "over" else 97500
    epoch = (now() // 1000 + 3) * 1000
    order = MODES[index % len(MODES) :] + MODES[: index % len(MODES)]

    def apply(t=None, job=None):
        s = epoch // 1000 + t if t else None
        return recorded(
            ask, "agenda_store", start=s, end=s + 3 if s else None, unit=sale, job=job
        )

    def cart():
        return recorded(ask, "lead_woo", op="cart", id=11)

    def page():
        result = recorded(ask, "pages", ids=[11])
        (result[1],) = result[1]
        return result

    data = {
        "case": case,
        "epoch": epoch,
        "initial": apply(announced),
        "prior": cart(),
        "reads": [],
    }
    todo = {k: 0 for k in order}
    used = {k: 0 for k in order}

    def act(key, record, interval):
        record["cart"] = cart()
        current = record["cart"][1] | {"quantity": 1}
        at = record["decision"] = now()
        permit = interval and host.eligible(
            current,
            SKU,
            record["db"]["price"],
            100000,
            now=at,
            start=interval[0],
            end=interval[1],
            allowed=case != "revoke",
            notified=record["db"]["notified"],
        )
        if permit:
            record["screen"] = display_cart(screens[key], interval[1])

    def scan(target):
        raw = page()
        batch = {"target": target, "page": raw, "users": []}
        data["reads"].append(batch)
        for key in order:
            if todo.get(key) != target:
                continue
            del todo[key]

            markup, hint = parse(raw[1], FORMAT[key])
            reply = lab.exchange(buddy, [key, markup])
            need(reply["key"] == key)
            row = {"db": reply, "hint": hint}
            batch["users"].append(row)
            if target:
                used[key] += 1
            if reply["notified"]:
                jobs.append(pool.submit(act, key, row, window(raw[1])))
            else:
                due = clock.timer(
                    LANES[key], epoch, reply["finish"], hint, used[key], allowed=True
                )
                if due is not None:
                    todo[key] = due

    operations = []
    previous = dict.fromkeys(order, 0)
    data.update(edits=[], arrivals=[])

    def signal(topic, sku, seq, when):
        if case != "lost":
            heapq.heappush(
                operations,
                (when + (2300 if case == "delay" else 0), "signal", (topic, sku, seq)),
            )

    jobs = []
    scan(0)
    need(now() < epoch)
    if actual:
        operations.extend(
            [
                (epoch + 1000 * actual, "start", None),
                (epoch + 1000 * (actual + 3), "end", None),
            ]
        )
    for seq, (offset, t) in enumerate(edits, 1):
        operations.append((epoch + offset, "edit", (t, seq)))
    if case == "revoke":
        operations.append((epoch + 300, "revoke", None))
    heapq.heapify(operations)
    while todo or operations:
        target = min(todo.values(), default=epoch + 20000)
        if not operations or target < operations[0][0]:
            wait(target)
            scan(target)
            continue
        at, op, args = heapq.heappop(operations)
        wait(at)
        if op == "edit":
            t, seq = args
            saving = apply(t)
            hook = recorded(ask, "knock_read")
            need(hook[1]["updates"] == 1 and hook[1]["sku"] == SKU)
            data["edits"].append([saving, hook])
            signal("edit", hook[1]["sku"], seq, hook[2])
        elif op == "signal":
            topic, sku, seq = args
            for _ in range(3 if case == "copies" else 1):
                seen = now()
                event = {"sku": sku, "seq": seq}
                data["arrivals"].append([at, seen, topic, event])
                for k, policy in LANES.items():
                    if k not in todo:
                        continue
                    nxt, previous[k] = clock.interrupt(
                        policy,
                        SKU,
                        epoch,
                        todo[k],
                        used[k],
                        previous[k],
                        seen,
                        topic,
                        event,
                        allowed=case != "revoke",
                    )
                    need(nxt is not None)
                    todo[k] = nxt
        elif op == "revoke":
            data["revoked"] = now()
            todo.clear()
        else:
            data[op] = apply(job=op)
            if op == "start":
                (msg,) = data[op][1]["signals"]
                signal("start", msg["sku"], 1, data[op][2])
                data["active"] = cart()
            else:
                data["boundary"] = cart()
    for job in jobs:
        job.result(timeout=6)
    if actual:
        wait(epoch + 1000 * (actual + 4) + 150)
    data["after"] = cart()
    return data


def run(smoke=False):
    signature = sources()
    with (
        patch.object(base, "ROUTE", ROUTE),
        patch.object(base, "CASES", CASES),
        patch.object(base, "trial", trial),
    ):
        doc = base.run(smoke)
    need(sources() == signature)
    return doc | {"writer": "knock", "sources": signature}


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--smoke"]))
    doc = run(bool(sys.argv[1:]))
    with tempfile.NamedTemporaryFile(
        prefix="ow-knock-", suffix=".json", delete=False
    ) as f:
        f.write(
            (
                json.dumps(
                    doc, sort_keys=True, ensure_ascii=False, separators=(",", ":")
                )
                + "\n"
            ).encode()
        )
        print(f.name, flush=True)

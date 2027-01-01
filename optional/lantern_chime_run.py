"""Local clock trial. Compare identical changes with and without revision handling."""

import heapq
import json
import sys
import tempfile
from unittest.mock import patch

from tools import lantern_chime as chime
from tools import lantern_knock as clock

from . import lantern_forecast_run as base
from . import lantern_knock_run as knock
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

UID = "ow-LEAD-B@shop.invalid"
COMMON = [(300, 8), (1500, 4)]
CASES = {
    "repeat": (10, COMMON),
    "steady": (6, []),
    "rush": (10, [(300, 2)]),
    "postpone": (6, [(300, 10)]),
    "second": (10, [(300, 8), (3800, 6)]),
    "third": (10, [(300, 8), (5100, 6)]),
    "copies": (10, COMMON),
    "reverse": (10, COMMON),
    "lose_first": (10, COMMON),
    "lose_last": (10, COMMON),
    "lose_four": (10, [(1000, 4)]),
    "lose_two": (10, [(300, 2)]),
    "delay": (10, [(300, 2)]),
    "lose_return": (10, [(300, 8), (5100, 10)]),
    "cancel": (6, [(300, None)]),
    "over": (6, []),
    "revoke": (10, [(1000, 4)]),
}
ROUTE = knock.ROUTE.replace(
    "require __DIR__.'/../lantern_knock.php';",
    "if ($role==='chime_read'){require __DIR__.'/../lantern_chime.php';exit(1);}\nrequire __DIR__.'/../lantern_knock.php';",
)


def sources():
    return knock.sources() | {
        name: base.digest((base.ROOT / name).read_bytes())
        for name in (
            "research/lantern-chime-plan.ko.md",
            "tools/lantern_chime.py",
            "optional/lantern_chime.php",
            "optional/lantern_chime_run.py",
        )
    }


def delivery(case, seq, epoch, t):
    if (
        case in ("lose_four", "lose_two")
        or (case == "lose_first" and seq == 1)
        or (case in ("lose_last", "lose_return") and seq == 2)
    ):
        return []
    if case == "reverse" and seq == 1:
        return [epoch + 3100]
    return [t + (2300 if case == "delay" else 0)] * (3 if case == "copies" else 1)


def encode(seq, hook, prior):
    check = hook["check"]
    notice = chime.Notice(
        UID,
        seq,
        hook["at"] // 1000 * 1000,
        check * 1000 if check else prior,
        check is None,
    )
    return {fmt: notice.render(fmt, approved=True).decode() for fmt in ("html", "ical")}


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

            markup, hint = parse(raw[1], "time")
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
                    "probe" if key in ("plain", "refresh") else "wait",
                    epoch,
                    reply["finish"],
                    hint,
                    used[key],
                    allowed=True,
                )
                if due is not None:
                    todo[key] = due

    operations = []
    previous = {k: None for k in order}
    data.update(edits=[], arrivals=[])
    prior = None
    jobs = []
    scan(0)
    prior = data["reads"][0]["users"][0]["hint"]
    need(prior and now() < epoch)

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
            hook = recorded(ask, "chime_read")
            body = encode(seq, hook[1], prior)
            data["edits"].append([saving, hook, body])
            if hook[1]["check"]:
                prior = hook[1]["check"] * 1000
            for deadline in delivery(case, seq, epoch, hook[2]):
                heapq.heappush(operations, (deadline, "signal", seq))
        elif op == "signal":
            seq = args
            seen = now()
            data["arrivals"].append([at, seen, seq])
            for k in order:
                if k not in todo or k == "plain":
                    continue
                if k == "early":
                    if not used[k]:
                        todo[k] = min(todo[k], seen)
                    continue
                fmt = "html" if k == "korean" else "ical"
                x = chime.parse(data["edits"][seq - 1][2][fmt].encode(), UID, fmt)
                old = previous[k]
                decision = chime.replace(
                    old, x, now=seen, allowed=case != "revoke", latest=k != "time"
                )
                if old == decision:
                    continue
                previous[k] = decision
                nxt = chime.due(
                    decision,
                    seen,
                    epoch + 14000,
                    allowed=True,
                    backup=epoch + 4500 if k == "refresh" and not used[k] else None,
                )
                if nxt is None:
                    del todo[k]
                else:
                    todo[k] = nxt
        elif op == "revoke":
            data["revoked"] = now()
            todo.clear()
        else:
            data[op] = apply(job=op)
            if op == "start":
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
    return doc | {"writer": "chime", "sources": signature}


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--smoke"]))
    doc = run(bool(sys.argv[1:]))
    with tempfile.NamedTemporaryFile(
        prefix="ow-chime-", suffix=".json", delete=False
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

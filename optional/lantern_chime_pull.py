"""Compare schedules with real HTTP/1.1 product and metadata reads at two offsets."""

import heapq
import json
import tempfile
from unittest.mock import patch

from . import lantern_chime_run as src
from . import lantern_chime_wire as wire
from .lantern_chime_run import (
    MODES,
    SKU,
    UID,
    base,
    chime,
    display_cart,
    encode,
    host,
    lab,
    need,
    now,
    parse,
    recorded,
    wait,
    window,
)

CASES = {
    case: (10, [(3800, 6)]) if case == "after" else src.CASES[case]
    for case in (
        "steady",
        "rush",
        "repeat",
        "after",
        "third",
        "lose_return",
        "postpone",
        "cancel",
        "over",
        "revoke",
    )
}
ARMS = dict(
    zip(
        MODES,
        [
            (2750, "product"),
            (4500, "product"),
            (2750, "html"),
            (2750, "ical"),
            (4500, "html"),
            (4500, "ical"),
        ],
        strict=True,
    )
)


def sources():
    return src.sources() | {
        name: base.digest((base.ROOT / name).read_bytes())
        for name in (
            "research/lantern-chime-pull-plan.ko.md",
            "optional/lantern_chime_pull.py",
            "optional/lantern_chime_wire.py",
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

    data["edits"] = []
    data["wire"] = []
    jobs = []

    def scan(target):
        keys = [k for k in order if todo.get(k) == target]
        product = []
        for k in keys:
            _, kind = ARMS[k]
            if not target or used[k] or kind == "product":
                product.append(k)
                continue
            del todo[k]
            used[k] += 1
            content = data["edits"][-1][2] if data["edits"] else data["registered"]
            begin = now()
            raw, receipt = wire.fetch(kind, content[kind].encode())
            x = chime.parse(raw, UID, kind)
            finish = now()
            due = chime.due(x, finish, epoch + 14000, allowed=case != "revoke")
            data["wire"].append([k, target, begin, finish, receipt, due])
            if due is not None:
                todo[k] = due
        if not product:
            return
        raw = page()
        batch = {"target": target, "page": raw, "users": []}
        data["reads"].append(batch)
        for key in product:
            del todo[key]
            markup, hint = parse(raw[1], "time")
            begin = now()
            received, receipt = wire.fetch("product", markup.encode())
            data["wire"].append([key, target, begin, now(), receipt, None])
            reply = lab.exchange(buddy, [key, received.decode()])
            need(reply["key"] == key)
            row = {"db": reply, "hint": hint}
            batch["users"].append(row)
            if target:
                used[key] += 1
            if reply["notified"]:
                jobs.append(pool.submit(act, key, row, window(raw[1])))
            elif not target:
                todo[key] = epoch + ARMS[key][0]
            elif used[key] < 2:
                nxt = hint + 500 if hint and hint > reply["finish"] else epoch + 10500
                if nxt > reply["finish"]:
                    todo[key] = nxt

    operations = []
    scan(0)
    prior = data["reads"][0]["users"][0]["hint"]
    need(prior and now() < epoch)
    data["registered"] = encode(
        0, {"check": prior // 1000, "at": data["initial"][2]}, prior
    )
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
        patch.object(base, "ROUTE", src.ROUTE),
        patch.object(base, "CASES", CASES),
        patch.object(base, "trial", trial),
    ):
        doc = base.run(smoke)
    need(sources() == signature)
    return doc | {"writer": "chime-pull", "sources": signature}


if __name__ == "__main__":
    doc = run()
    with tempfile.NamedTemporaryFile(
        prefix="ow-chime-pull-", suffix=".json", delete=False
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

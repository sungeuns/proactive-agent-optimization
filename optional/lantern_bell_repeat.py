"""Fresh-store counterexample: remember departures or pay for current API carts."""

import json
import tempfile
from unittest.mock import patch

from . import lantern_bell_run as run
from .lantern_bell_run import (
    ACTIVE,
    ALL,
    DURATION,
    MODES,
    PLAN,
    agent,
    base,
    lab,
    need,
    now,
    pid,
    recorded,
    show,
    tag,
    wait,
)
from .lantern_forecast_trial import canonical


def sources():
    return run.sources() | {
        s: base.digest((base.ROOT / s).read_bytes())
        for s in (
            "research/lantern-bell-repeat-plan.ko.md",
            "optional/lantern_bell_repeat.py",
        )
    }


def schedule(previous, waiting, current):
    queue = [s for s in waiting if s not in current] + sorted(
        set(previous) - set(current)
    )
    need(len(current) <= 2 and len(queue) == len(set(queue)))
    count = 2 - len(current)
    return current + queue[:count], queue[count:]


def measure(path, ask, buddy, screens, pool, index, case):
    data = {
        "case": case,
        "plugin": ask("tag", op="activate"),
        "reads": [],
        "denied": {},
    }
    cutoff = data["cutoff"] = now() // 1000 + 3000
    for test in (
        "cookie",
        "logged",
        "off",
        "oversize",
        "extra",
        "auth",
        "wrong",
        "ended",
    ):
        data["denied"][test] = ask(
            "bell",
            op="snapshot",
            until=1 if test == "ended" else cutoff,
            etag=None,
            test=test,
        )["list"]
    previous = None
    past = {k: [] for k in ("sale", "cap")}
    backlog = {k: [] for k in ("sale", "cap")}
    native = set()
    agent.initial(path, "demo", dict.fromkeys(ALL, 100000))

    def cart(s):
        return recorded(ask, "tag_rates", mode="standard", id=pid(s))

    def present(k, s, row, stop):
        row["screen"] = show(screens[k], s, stop)

    def read(t, row, stop):
        nonlocal previous
        saved = previous
        tag_before = agent.etag(saved) if saved else None
        snapshot = row["snapshot"] = recorded(
            ask, "bell", op="snapshot", until=cutoff, etag=tag_before
        )
        info = snapshot[1]
        listed = info["list"]
        current = listed["raw"].encode()
        tasks = agent.advance(
            path, "demo", t + 2, listed["code"], listed["tag"], current
        )
        previous = current or saved
        items = agent.parse(previous, listed["tag"])
        old = agent.parse(saved, tag_before) if saved else {}
        need(set(items) == set(ALL))
        row["users"] = []
        row["cards"] = {}
        row["local"] = []
        row["native"] = []
        row["backlog"] = {}
        order = MODES[t % 6 :] + MODES[: t % 6]
        choices = {}
        if t < 0:
            choices = {k: ALL for k in MODES[:-1]}
            choices["only"] = []
        else:
            for k in ("sale", "cap"):
                need(info[k]["code"] == 200 and info[k]["pages"] <= 1)
                current_skus = sorted(
                    v["sku"] for v in json.loads(info[k]["raw"]) if v["sku"] in ACTIVE
                )
                choices[k], backlog[k] = schedule(past[k], backlog[k], current_skus)
                row["backlog"][k] = list(backlog[k])
                past[k] = current_skus
            choices["only"] = past["cap"]
            native.intersection_update(choices["only"])
            choices["stored"] = [s for s in ACTIVE if sum(items[s]) <= 100000]
            choices["edges"] = [
                s
                for s in ACTIVE
                if (sum(items[s]) <= 100000) != (sum(old[s]) <= 100000)
            ]
        choices["local"] = tasks
        jobs = []
        for k in order:
            for s in choices[k]:
                need(t < 0 or s in ACTIVE)
                if k == "only":
                    item = {"sku": s, "cart": cart(s)}
                    row["native"].append(item)
                    current_cart = agent.cart.receipt(item["cart"][1]["after"])
                    need(
                        current_cart["sku"] == s
                        and item["cart"][1]["after"]["id"] == pid(s)
                    )
                    if current_cart["total"] > 100000:
                        native.discard(s)
                        continue
                    if s in native:
                        continue
                    native.add(s)
                    need(current_cart["total"] == 100000)
                elif k == "local":
                    item = {"sku": s, "cart": cart(s)}
                    row["local"].append(item)
                    amount = agent.confirm(
                        path, "demo", t + 2, s, item["cart"][1]["after"]
                    )
                    need(amount == 100000)
                else:
                    if s not in row["cards"]:
                        row["cards"][s] = tag.page(ask, s, "card", cutoff)[0]
                    html = row["cards"][s][1]["body"]
                    db = lab.exchange(buddy, [k + "-" + s, html])
                    need(db["key"] == k + "-" + s)
                    item = {"db": db}
                    row["users"].append(item)
                    if not db["notified"]:
                        continue
                    item["cart"] = cart(s)
                    result = agent.cart.assess(
                        html.encode(),
                        s,
                        100000,
                        agent.cart.receipt(item["cart"][1]["after"]),
                    )
                    need(
                        result["action"] == "matches"
                        and db["price"] == result["total"]
                        and db["unit"] == result["unit"]
                    )
                item["decision"] = now()
                need(t >= 0 and s in ACTIVE and item["decision"] + 900 < stop)
                jobs.append(pool.submit(present, k, s, item, stop))
        row["finished"] = now()
        return jobs

    init = {"move": recorded(ask, "bell", op="move", n=0)}
    data["reads"].append(init)
    need(not read(-1, init, None))
    agent.withdraw(path, "demo", "LOC04")
    data["revoked"] = now()
    epoch = data["epoch"] = now() + 1500
    jobs = []
    for t, n in enumerate(PLAN):
        at = epoch + t * DURATION
        wait(at)
        row = {"move": recorded(ask, "bell", op="move", n=n)}
        for job in jobs:
            job.result(timeout=3)
        row["truth"] = cart(ALL[max(1, n) - 1])
        data["reads"].append(row)
        jobs = read(t, row, at + DURATION)
        need(row["finished"] < at + DURATION)
        print(
            t,
            n,
            row["finished"] - at,
            row["snapshot"][1]["list"]["queries"],
            [u["db"]["key"] for u in row["users"] if u["db"]["notified"]],
            [u["sku"] for u in row["local"]],
            flush=True,
        )
        if case == "smoke" and t == 3:
            break
    for job in jobs:
        job.result(timeout=10)
    return data


def repeat():
    original = sources()
    with patch.object(run, "measure", measure):
        result = run.run()
    need(original == sources())
    return dict(result, writer="bell_repeat", sources=original)


if __name__ == "__main__":
    data = repeat()
    with tempfile.NamedTemporaryFile(
        prefix="ow-bell-next-", suffix=".json", delete=False
    ) as f:
        f.write(canonical(data))
        print(f.name)

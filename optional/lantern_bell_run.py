"""Compare live one-item and list-driven watches over repeated threshold crossings."""

import json
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import lantern_bell as agent
from tools.lantern_tag import profile

from . import lantern_bell_shop as shop
from . import lantern_rollcall_run as shared
from . import lantern_tag_run as tag
from .lantern_rollcall_run import (
    ACTIVE,
    ALL,
    base,
    calibrate,
    lab,
    need,
    now,
    pid,
    recorded,
    show,
    wait,
)

MODES = ("sale", "cap", "stored", "only", "edges", "local")
DURATION = 6500
PLAN = (
    0,
    1,
    1,
    11,
    7,
    1,
    3,
    4,
    15,
    1,
    5,
    0,
    1,
    9,
    7,
    1,
    6,
    18,
    1,
    0,
    0,
    1,
    5,
    13,
    16,
    1,
    0,
)
PHP = base.ROOT / "optional/lantern_bell_buddy.php"


def sources():
    return tag.sources() | {
        p: base.digest((base.ROOT / p).read_bytes())
        for p in (
            "research/lantern-bell-plan.ko.md",
            "tools/lantern_bell.py",
            "tools/lantern_bell_plugin.py",
            "tools/lantern_tag_local.py",
            "tools/bookmark_kit.py",
            "optional/lantern_bell.php",
            "optional/lantern_bell_buddy.php",
            "optional/lantern_bell_run.py",
            "optional/lantern_bell_shop.py",
            "optional/lantern_tag_rates.py",
            "optional/lantern_tag_rates.php",
            "woocommerce/offerwatch-tag/list.php",
        )
    }


def profiles():
    result = {}
    for k in MODES[:-1]:
        for s in ALL:
            result[k + "-" + s] = profile(f"tea{len(result) + 1}.example.com", "card")
    return result


def trial(*args):
    with tempfile.TemporaryDirectory(
        dir=base.ROOT / "artifacts", prefix="bell-agent-"
    ) as temp:
        return measure(Path(temp) / "watch.sqlite", *args)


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
        order = MODES[t % 6 :] + MODES[: t % 6]
        choices = {}
        if t < 0:
            choices = {k: ALL for k in MODES[:-1]}
        else:
            for k in ("sale", "cap"):
                need(info[k]["code"] == 200 and info[k]["pages"] <= 1)
                choices[k] = sorted(
                    v["sku"] for v in json.loads(info[k]["raw"]) if v["sku"] in ACTIVE
                )
            choices["stored"] = choices["only"] = [
                s for s in ACTIVE if sum(items[s]) <= 100000
            ]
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
                if k == "local":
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


def run(smoke=False):
    signature = sources()
    panels = {
        key + name: ("OfferWatch  /  " + key, "배송비 포함  " + cost + "원")
        for key in ALL
        for name, cost in (("exact", "100,000"), ("wrong", "100,001"))
    }
    db = lab.runtime.database
    opener = lab.service

    @contextmanager
    def send_profiles(cmd, env, location):
        with opener(cmd, env, location) as proc:
            proc.stdin.write(json.dumps(profiles()).encode() + b"\n")
            proc.stdin.flush()
            yield proc

    @contextmanager
    def temp_tables(dest, location, exe, env):
        with (
            tempfile.TemporaryDirectory(
                dir=base.ROOT / "artifacts", prefix="bell-tmp-"
            ) as d,
            db(dest, location, exe, dict(env, TMPDIR=d)) as password,
        ):
            yield password

    with (
        shop.install(),
        patch.object(lab.runtime, "database", temp_tables),
        patch.object(lab, "service", send_profiles),
        patch.object(base, "PHP", PHP),
        patch.object(base, "ROUTE", ""),
        patch.object(base.woo, "ROLE", shared.ROUTE + base.woo.ROLE),
        patch.object(base.woo, "PRICES", shop.PRICES),
        patch.object(base, "SKU", ALL[1]),
        patch.object(base, "MODES", MODES),
        patch.object(base, "CASES", {"smoke" if smoke else "bell": None}),
        patch.object(base, "trial", trial),
        patch.object(base.display.Screen, "calibrate", calibrate),
        patch.dict(base.display.PANEL, panels),
    ):
        doc = base.run()
    need(signature == sources())
    return dict(doc, writer="bell", sources=signature)


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--smoke"]))
    doc = run(bool(sys.argv[1:]))
    with tempfile.NamedTemporaryFile(
        prefix="ow-bell-", suffix=".json", delete=False
    ) as f:
        f.write(
            (
                json.dumps(
                    doc, sort_keys=True, ensure_ascii=False, separators=(",", ":")
                )
                + "\n"
            ).encode()
        )
        print(f.name)

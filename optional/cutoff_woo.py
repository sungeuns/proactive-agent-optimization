"""In-flight Woo sale edits and scheduled boundaries in a disposable CLI-only shop."""

import argparse
import json
import math
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from statistics import median
from unittest.mock import patch

from tools import store_clock as clock
from tools.sale_times import require

from . import lead_woo as native
from .sprint_woo import CART, POLICY

REPORT = native.REPORT.with_name("cutoff-woo.json")
ROLE = "if ($role==='cutoff_woo') {cut_run($input);exit(1);}\n"
STAGES = ("loaded", "rated", "built", "read")
SCENARIOS = ("cancel", "shorten", "extend", "reopen", "unchanged")


@contextmanager
def store():
    runtime = native.runtime
    original = runtime.store
    path = Path(__file__).resolve().with_suffix(".php")

    @contextmanager
    def inject(*args, **kwargs):
        boot = runtime.HERE / "bootstrap.php"
        require(
            boot.parent.parent == Path("/tmp") and boot.parent.name.startswith("tmp")
        )
        marker = "ob_start();"
        src = boot.read_text()
        require(src.count(marker) == 1 and "'" not in str(path))
        boot.write_text(
            src.replace(
                marker,
                "if ($role==='cutoff_woo') require '" + str(path) + "';\n" + marker,
            )
        )
        with original(*args, **kwargs) as ask:
            yield ask

    with (
        patch.object(native, "ROLE", native.ROLE + ROLE),
        patch.object(runtime, "store", inject),
        native.shop() as (ask, ids, _),
    ):
        require(ids["LEAD-B"] == 11)
        require(ask("terms", cost=2500, threshold=100000)["fee"] == 2500)
        yield Shop(ask)
        require(ask("orders")["count"] == 0)


class Shop:
    def __init__(self, ask):
        self.ask = ask
        self.identities = {}

    def normalize(self, snapshot):
        value = snapshot.get("instance")
        if value:
            snapshot["instance"] = self.identities.setdefault(
                value, len(self.identities) + 1
            )
        return snapshot

    def edit(self, *actions, gate=False):
        rows = self.ask("cutoff_woo", op="edit", actions=actions, gate=gate)
        for row in rows:
            self.normalize(row["data"])
        return rows

    def quote(self, prior=None, gate="", wake=0, *, next_second=False):
        record = {"began": clock.millis(), "calls": []}

        def fetch(path, key, body):
            nonlocal result
            nonce = secrets.token_hex(16)
            status, result, data, marks, checked, final = self.ask(
                "cutoff_woo",
                op="cart",
                route=path.removeprefix(clock.API),
                key=key,
                nonce=nonce,
                body=body,
                gate=gate,
                wake=wake,
                next_second=next_second,
            )
            require(status in (200, 201) and result)
            raw = clock.compact(data)
            record["calls"].append([status, len(raw)])
            if data["items"]:
                ext = data["items"][0]["extensions"].get("offerwatch-window") or None
                if ext:
                    require(ext.pop("check") == nonce)
                    self.normalize(ext)
                record.update(
                    marks=marks,
                    checked=checked,
                    window=ext,
                    final=self.normalize(final),
                )
            return raw, result

        result = None
        if prior is None:
            amount = clock.fresh(fetch, POLICY, lambda: None)
        else:
            raw, _ = fetch(CART, prior, None)
            amount = clock.decode_cart(
                json.loads(raw), POLICY["item"], POLICY["postal"]
            )
        record.update(arrived=clock.millis(), amount=amount)
        return record, result

    def overlap(self, key, actions, stage, *, next_second=False):
        with ThreadPoolExecutor(max_workers=2) as pool:
            job = pool.submit(self.edit, *actions, gate=True)
            result, newkey = self.quote(key, stage, next_second=next_second)
            edits = job.result()
        return result, newkey, edits

    def race(self, key, actions, stage, *, next_second=False):
        result, newkey, edits = self.overlap(
            key, actions, stage, next_second=next_second
        )
        retry, _ = self.quote(newkey)
        fresh, _ = self.quote()
        return {"edits": edits, "inflight": result, "retry": retry, "fresh": fresh}


def trial(shop, stage, name):
    shop.edit(None)
    now = math.ceil(time.time())
    begin = now - 20
    end = now + (2 if name == "extend" else 60)
    seed = shop.edit([begin, end])[0]
    first, key = shop.quote()
    require(first["window"] and first["window"]["until"] == end)
    actions = {
        "cancel": [None],
        "shorten": [[begin, now + 2]],
        "extend": [[begin, now + 60]],
        "reopen": [None, [begin, end]],
        "unchanged": [[begin, end]],
    }[name]
    outcome = shop.race(key, actions, stage)
    return dict(stage=stage, name=name, seed=seed, first=first, **outcome)


def boundary(shop, stage):
    shop.edit(None)
    end = math.ceil(time.time()) + 3
    begin = end - 30
    seed = shop.edit([begin, end])[0]
    first, key = shop.quote()
    cutoff = end * 1000
    time.sleep(max(0, (cutoff - 700 - clock.millis()) / 1000))
    at, key = shop.quote(key, stage, cutoff + 110)
    immediate, key = shop.quote(key)
    time.sleep(max(0, (cutoff + 1050 - clock.millis()) / 1000))
    after, key = shop.quote(key)
    fresh, _ = shop.quote()
    late = shop.edit([begin, end + 30])[0]
    resume, _ = shop.quote(key)
    return {
        "stage": stage,
        "seed": seed,
        "first": first,
        "at": at,
        "immediate": immediate,
        "after": after,
        "fresh": fresh,
        "late": late,
        "resume": resume,
    }


def measure():
    stores = []
    for order in (1, -1):
        with store() as shop:
            cases = []
            for stage in STAGES[::order]:
                for name in SCENARIOS[::order]:
                    row = trial(shop, stage, name)
                    cases.append(row)
                    print(
                        stage,
                        name,
                        [
                            (
                                q["amount"][-1],
                                q["window"] and q["window"]["instance"],
                                q["window"] and q["window"]["until"],
                            )
                            for q in (row["inflight"], row["retry"], row["fresh"])
                        ],
                        flush=True,
                    )
            edges = [boundary(shop, stage) for stage in ("loaded", "built")[::order]]
            stores.append(
                {"cases": cases, "edges": edges, "versions": shop.ask("versions")}
            )
    return {"stores": stores, "orders": 0}


def delayed():
    """Follow-up: cross a clock second after the PUT before pricing the loaded cart."""
    rows = []
    with store() as shop:
        for stage in ("loaded", "rated"):
            for name in ("extend", "shorten", "unchanged"):
                shop.edit(None)
                now = math.ceil(time.time())
                begin = now - 20
                old = now + (10 if name == "extend" else 60)
                new = now + (10 if name == "shorten" else 60)
                seed = shop.edit([begin, old])[0]
                first, key = shop.quote()
                r = shop.race(key, [[begin, new]], stage, next_second=True)
                rows.append(dict(stage=stage, name=name, seed=seed, first=first, **r))
                print(
                    stage,
                    name,
                    r["inflight"]["window"]["read"],
                    r["edits"][0]["saved"],
                    flush=True,
                )
    return rows


DEAL = [97500, 2500, 0, 100000]
REGULAR = [111000, 0, 0, 111000]


def repeat_change():
    """Try a second merchant write after the retry has taken its last DB sample."""
    cases = []
    with store() as shop:
        for name in ("cancel", "reopen", "shorten", "unchanged"):
            shop.edit(None)
            now = math.ceil(time.time())
            begin = now - 20
            old = [begin, now + 10]
            new = [begin, now + 60]
            seed = shop.edit(old)[0]
            first, key = shop.quote()
            initial, key, updates = shop.overlap(key, [new], "built")
            final = {
                "cancel": [None],
                "reopen": [None, new],
                "shorten": [old],
                "unchanged": [new],
            }[name]
            retry, key, edits = shop.overlap(key, final, "read")
            confirm, _ = shop.quote(key)
            fresh, _ = shop.quote()
            cases.append(
                {
                    "name": name,
                    "seed": seed,
                    "first": first,
                    "initial": initial,
                    "updates": updates,
                    "retry": retry,
                    "edits": edits,
                    "confirm": confirm,
                    "fresh": fresh,
                }
            )
            print(
                name, retry["window"]["until"], edits[-1]["data"]["until"], flush=True
            )
    return cases


def signature(row):
    return (
        (row["instance"], row["from"], row["until"])
        if row and row["instance"]
        else None
    )


def check_snapshot(row):
    require(set(row) == {"instance", "from", "until", "price", "ms", "us"})
    require(type(row["us"]) is int and row["us"] >= 0 and type(row["ms"]) is int)
    if row["instance"] is None:
        require(row["price"] == row["from"] == row["until"] == 0)
    else:
        require(type(row["instance"]) is int and row["instance"] > 0)
        require(row["price"] == 97500 and 0 < row["from"] < row["until"])


def check_quote(row, three=False):
    check_snapshot(row["final"])
    require(
        set(row)
        == {
            "began",
            "arrived",
            "marks",
            "checked",
            "window",
            "final",
            "calls",
            "amount",
        }
    )
    require([code for code, _ in row["calls"]] == ([200, 200, 201] if three else [200]))
    require(all(0 < size < clock.LIMIT for _, size in row["calls"]))
    require(row["amount"] in (DEAL, REGULAR) and row["checked"] is not three)
    marks = row["marks"]
    require(
        row["began"]
        <= marks["rates"]
        <= marks["built"]
        <= row["final"]["ms"]
        <= row["arrived"]
    )
    if not three:
        require(row["began"] <= marks["loaded"] <= marks["rates"])
    info = row["window"]
    if info:
        require(set(info) == {"campaign", "instance", "from", "until", "read"})
        require(info["campaign"] == "lamp" and type(info["instance"]) is int)
        require(row["began"] // 1000 <= info["read"] <= row["arrived"] // 1000)
        require(info["from"] <= info["read"] < info["until"] and row["amount"] == DEAL)


def barrier(row, stage):
    marks = row["marks"]
    path = [
        marks["loaded"],
        marks["rates"],
        marks["built"],
        row["final"]["ms"],
        row["arrived"],
    ]
    pos = STAGES.index(stage)
    require(path[pos] <= marks["hold"] <= marks["released"] <= path[pos + 1])


def check_race(case, delayed=False, repeated=False):
    stage, name = case["stage"], case["name"]
    first, q, again, fresh = [case[k] for k in ("first", "inflight", "retry", "fresh")]
    for i, row in enumerate((first, q, again, fresh)):
        check_quote(row, i in (0, 3))
    require(first["arrived"] <= q["began"] < q["arrived"] <= again["began"])
    require(again["arrived"] <= fresh["began"] and again["amount"] == fresh["amount"])
    barrier(q, stage)
    edits = case["edits"]
    require(len(edits) == (2 if name == "reopen" else 1))
    t = q["marks"]["hold"]
    for edit in edits:
        check_snapshot(edit["data"])
        require(t <= edit["begin"] <= edit["saved"] <= edit["data"]["ms"])
        t = edit["data"]["ms"]
    require(t <= q["marks"]["released"])
    initial = case["seed"]["data"]
    check_snapshot(initial)
    end = edits[-1]["data"]
    require(case["seed"]["saved"] <= first["began"])
    require(
        signature(initial) == signature(first["window"]) == signature(first["final"])
        and initial["price"] == 97500
    )
    if repeated:
        initial = case["updates"][0]["data"]
        check_snapshot(initial)
        require(initial["instance"] == first["window"]["instance"])
    require(signature(q["final"]) == signature(initial if stage == "read" else end))
    if name == "cancel":
        require(
            end["price"] == 0 and end["instance"] is None and again["amount"] == REGULAR
        )
    else:
        require(end["price"] == 97500 and end["from"] == initial["from"])
        require((name == "reopen") == (initial["instance"] != end["instance"]))
        if name == "reopen":
            require(
                edits[0]["data"]["instance"] is None and edits[0]["data"]["price"] == 0
            )
        length = 50 if delayed or repeated else 58
        require(
            end["until"] - initial["until"]
            == {"extend": length, "shorten": -length}.get(name, 0)
        )
        require(again["amount"] == DEAL)
    for row in (again, fresh):
        require(signature(row["final"]) == signature(end))
        eligible = end["until"] * 1000 > row["arrived"]
        require(signature(row["window"]) == (signature(end) if eligible else None))
    if delayed:
        require(q["window"]["read"] * 1000 > edits[-1]["saved"])


def checked_edge(edge):
    a, b, c, d, e, f = [
        edge[n] for n in ("first", "at", "immediate", "after", "fresh", "resume")
    ]
    last = 0
    for i, row in enumerate((a, b, c, d, e, f)):
        check_quote(row, i in (0, 4))
        require(last <= row["began"])
        last = row["arrived"]
    barrier(b, edge["stage"])
    require(signature(edge["seed"]["data"]) == signature(a["window"]))
    require(signature(edge["late"]["data"]) == signature(f["window"]))
    end = a["window"]["until"] * 1000
    require(b["marks"]["hold"] < end and end + 110 <= b["marks"]["released"])
    require(b["arrived"] <= c["arrived"] < end + 1000 and d["began"] >= end + 1000)
    require(b["amount"] == c["amount"] == DEAL and c["window"] is None)
    require(
        d["amount"] == e["amount"] == REGULAR and d["window"] is e["window"] is None
    )
    require(
        e["arrived"] <= edge["late"]["begin"] <= edge["late"]["saved"] <= f["began"]
    )
    require(f["amount"] == DEAL and f["window"]["until"] * 1000 == end + 30000)
    require(
        f["window"]["from"] == a["window"]["from"]
        and f["window"]["instance"] != a["window"]["instance"]
    )
    return [
        b["arrived"] - end,
        c["arrived"] - end,
        d["arrived"] - end,
        bool(b["window"]),
        f["arrived"] - end,
    ]


def replay(cases, remaining=3000):
    modes = ["price", "saved", "window", "sql_stop", "sql_retry", "twice"]
    out = {}
    for mode in modes:
        hits = bad = missed = extra = 0
        errors = {stage: 0 for stage in STAGES}
        for case in cases:
            base = case["first"]["window"]
            q = case["inflight"]
            last = case["edits"][-1]["data"]
            conflict = signature(q["window"]) != signature(q["final"])
            if mode == "twice" or (mode == "sql_retry" and conflict):
                extra += 1
                q = case["retry"]
            target = q["arrived"] + remaining
            truth = (
                last["price"] == 97500
                and last["instance"] == base["instance"]
                and target <= last["until"] * 1000
            )
            price = q["amount"] == DEAL
            w = q["window"]
            if mode == "price":
                permit = price
            elif mode == "saved":
                permit = price and target <= base["until"] * 1000
            else:
                permit = (
                    price
                    and bool(w)
                    and w["instance"] == base["instance"]
                    and target <= w["until"] * 1000
                )
                if mode.startswith("sql_"):
                    permit = (
                        permit
                        and signature(w) == signature(q["final"])
                        and q["final"]["price"] == q["amount"][0]
                    )
            hits += permit and truth
            missed += truth and not permit
            bad += permit and not truth
            errors[case["stage"]] += permit and not truth
        out[mode] = {
            "hits": hits,
            "missed": missed,
            "wrong": bad,
            "get": len(cases) + extra,
            "false_by_stage": errors,
        }
    return out


def span(values):
    return [min(values), median(values), max(values)]


def repeated_results(cases):
    require([c["name"] for c in cases] == ["cancel", "reopen", "shorten", "unchanged"])
    follow = []
    for c in cases:
        a = c["initial"]
        check_quote(c["first"], True)
        check_quote(a)
        barrier(a, "built")
        (edit,) = c["updates"]
        require(
            a["marks"]["hold"]
            <= edit["begin"]
            <= edit["saved"]
            <= a["marks"]["released"]
        )
        require(
            signature(c["first"]["window"])
            == signature(a["window"])
            != signature(a["final"])
        )
        require(
            signature(edit["data"])
            == signature(a["final"])
            == signature(c["retry"]["window"])
        )
        require(a["window"]["instance"] == a["final"]["instance"])
        require(a["final"]["until"] == a["window"]["until"] + 50)
        require(
            c["first"]["arrived"] <= a["began"] <= a["arrived"] <= c["retry"]["began"]
        )
        row = {
            "stage": "read",
            "name": c["name"],
            "seed": c["seed"],
            "updates": c["updates"],
            "first": c["first"],
            "edits": c["edits"],
            "inflight": c["retry"],
            "retry": c["confirm"],
            "fresh": c["fresh"],
        }
        check_race(row, repeated=True)
        follow.append(row)
    score = replay(follow, 20000)["sql_stop"]
    score["get"] += len(follow)
    return score


def grade(data):
    require(data["orders"] == 0 and len(data["stores"]) == 2)
    cases, edges = [], []
    for shop, order in zip(data["stores"], (1, -1), strict=True):
        require(
            shop["versions"]["woocommerce"] == "11.4.1"
            and shop["versions"]["wordpress"] == "7.2"
        )
        expected = [(s, n) for s in STAGES[::order] for n in SCENARIOS[::order]]
        require([(c["stage"], c["name"]) for c in shop["cases"]] == expected)
        require(
            tuple(c["stage"] for c in shop["edges"]) == ("loaded", "built")[::order]
        )
        for c in shop["cases"]:
            check_race(c)
        cases.extend(shop["cases"])
        edges.extend(checked_edge(c) for c in shop["edges"])
    delayed = data["delayed"]
    require(
        [(c["stage"], c["name"]) for c in delayed]
        == [(s, n) for s in STAGES[:2] for n in ("extend", "shorten", "unchanged")]
    )
    for c in delayed:
        check_race(c, True)
    first = [c["inflight"] for c in cases]
    return {
        "choices": replay(cases),
        "delayed_20s": replay(delayed, 20000),
        "second_read_20s": repeated_results(data["repeat"]),
        "edges": edges,
        "saved_to_arrival_ms": span(
            [c["inflight"]["arrived"] - c["edits"][-1]["saved"] for c in cases]
        ),
        "db_read_us": span([q["final"]["us"] for q in first]),
        "held_ms": span([q["marks"]["released"] - q["marks"]["hold"] for q in first]),
        "get_ms": span([q["arrived"] - q["began"] for q in first]),
        "retry_ms": span(
            [c["retry"]["arrived"] - c["inflight"]["arrived"] for c in cases]
        ),
        "fresh_ms": span([c["fresh"]["arrived"] - c["fresh"]["began"] for c in cases]),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    cli.add_argument("--delayed", action="store_true")
    cli.add_argument("--repeat", action="store_true")
    args = cli.parse_args()
    if args.measure or args.delayed or args.repeat:
        result = measure() if args.measure else json.loads(REPORT.read_bytes())
        if args.measure or args.delayed:
            result["delayed"] = delayed()
        if args.measure or args.repeat:
            result["repeat"] = repeat_change()
        grade(result)
        REPORT.write_bytes(clock.compact(result) + b"\n")
    print(json.dumps(grade(json.loads(REPORT.read_bytes())), indent=2))

"""Measured post-edit screens. Only isolated local stores and approved fixture SKUs."""

import argparse
import json
import select
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.sale_times import require, unique

from . import fold
from . import rung_store as fixture
from . import stamp_screen as host
from .fold import clock, digest
from .standby_base import shared_pool
from .woo import runtime as woo

OUT = fixture.OUT.with_name("standby.json")
PLAN = fixture.PLAN.with_name("standby-plan.ko.md")
PIN = "50c6702a8215c277b40e17830e2055899a25e4d20fb35ebe240ed4696fd2bc83"
TRIALS = [
    (t, kind, fmt, True)
    for t in (600, 800, 1100)
    for kind, fmt in (
        ("file", "json"),
        ("pool", "json"),
        ("same", "json"),
        ("same", "html"),
    )
] + [(800, "same", fmt, False) for fmt in ("unit", "html", "json")]


def script(root):
    here = woo.HERE.resolve()
    require(here.name.startswith("ow-voucher-") and here.parent == Path("/tmp"))
    source = (here / "bootstrap.php").read_text()
    target = Path(fixture.__file__).with_suffix(".php")
    include = "require " + json.dumps(str(target)) + ";"
    boot = target.read_text().removeprefix("<?php\n")
    stop = "ow_reply(['applied'=>true]);"
    helper = Path(fixture.lab.__file__).with_suffix(".php").read_text()
    functions = helper[
        helper.index("function patrol_refusal(") : helper.index(
            "if ($role === 'patrol_edit') {"
        )
    ]
    require(
        source.count(include)
        == boot.count(stop)
        == source.count("stream_get_contents(STDIN)")
        == 1
    )
    hook = boot.replace(
        stop,
        "$edited = (int)floor(microtime(true)*1000);\n"
        + functions
        + "\nrequire "
        + json.dumps(str(Path(__file__).with_suffix(".php")))
        + ";",
    )
    path = here / "standby.php"
    with path.open("x") as f:
        f.write(
            source.replace(include, hook).replace(
                "stream_get_contents(STDIN)", "fgets(STDIN, 1024)"
            )
        )
    flags = [
        "opcache.enable_cli=1",
        f"opcache.file_cache={root / 'opcache'}",
        "opcache.file_cache_only=1",
        "memory_limit=512M",
        "max_execution_time=30",
        "display_errors=stderr",
        "sendmail_path=/bin/false",
        "allow_url_fopen=0",
        "date.timezone=UTC",
    ]
    return [
        *woo.binaries()[2],
        *(arg for flag in flags for arg in ("-d", flag)),
        path,
        "rung_edit",
    ]


@contextmanager
def writer(rt, cmd, mapping, edition, *, settings=None):
    root = rt["root"]
    marker = root / "standby-edition"
    marker.write_text(edition)
    info = {"invoked": clock()}
    with subprocess.Popen(
        cmd,
        cwd=root,
        env=rt["env"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        bufsize=0,
    ) as proc:

        def read():
            require(select.select([proc.stdout], [], [], 8)[0])
            line = proc.stdout.readline(8192)
            require(line.endswith(b"\n"), "Missing writer result")
            return json.loads(line, object_pairs_hook=unique)

        def query(item):
            require(item in fixture.lab.SKUS)
            proc.stdin.write(f"{edition} {item}\n".encode())
            return read()["result"]

        try:
            data = fixture.config(2, mapping) if settings is None else settings
            proc.stdin.write((json.dumps(data) + "\n").encode())
            info["sample"] = read()
            info["received"] = clock()
            yield info, query
            proc.stdin.close()
            info.update(read())
            require(proc.wait(timeout=6) == 0)
        finally:
            if proc.poll() is None:
                proc.kill()
            marker.write_text("retired")


def guard(ask, rt, cmd, mapping):
    checks = []
    key = mapping["gain"]
    for i, fee in enumerate([300, 301, None]):
        with writer(rt, cmd, mapping, f"e{100 + i}") as (state, quote):
            if fee:
                (rt["root"] / "standby-edition").write_text("retired")
                require(
                    ask("rung_edit", **(fixture.config(2, mapping) | {"special": fee}))
                    == {"applied": True}
                )
                state["obsolete"] = quote(key)
                state["attempted"] = clock()
                require(
                    state["obsolete"] is None
                    and state["attempted"] < state["sample"][0] + 3000
                )
                state["fresh"] = ask("stamp_one", sku=key)
        require(not state["guests"])
        checks.append(state)
    return checks


def observe(send, get, order, reader, workers):
    def quote(item):
        start = clock()
        cart = reader(item)
        stop = clock()
        require(not cart["rejected"] and len(cart["rows"]) == 1)
        key, *amounts = cart["rows"][0]
        require(item == key)
        row = [key, *map(int, amounts)]
        send({"item": item, "at": stop, "row": row})
        return [start, stop, row]

    jobs = {}
    while True:
        request = get()
        if request == {"done": True}:
            break
        sku = request["item"]
        require(request == {"item": sku} and sku in order and sku not in jobs)
        jobs[sku] = workers.submit(quote, sku)
    carts = {sku: future.result() for sku, future in jobs.items()}
    send({"end": True})
    return dict(carts=carts, **get())


def session(swap, trials=TRIALS):
    node = shutil.which("node")
    mapping = fixture.roles(swap)
    order = [mapping[k] for k in ("gain", "price", "late", "restock")]
    if swap:
        order.reverse()
    with (
        host.store(fixture) as (ask, ids, rt),
        fold.observer(dispatch=True) as (browser, send, get),
        shared_pool(rt) as pooled,
        ThreadPoolExecutor(4) as concurrent,
        ThreadPoolExecutor(1) as serial,
        TemporaryDirectory(dir=OUT.parents[2], prefix=".standby-") as temp,
    ):
        cmd = script(rt["root"])
        shop = {
            "swap": swap,
            "versions": ask("versions"),
            "browser": browser,
            "order": order,
            "startup": pooled.startup,
            "cases": [],
        }

        def file_quote(sku):
            return ask("stamp_one", sku=sku)

        def edit(step):
            require(
                ask("rung_edit", **fixture.config(step, mapping)) == {"applied": True}
            )

        edit(0)
        before = shop["before"] = fixture.lab.sample(node, ids, rt)
        for i, (t, kind, fmt, dense, *timing) in enumerate(
            reversed(trials) if swap else trials
        ):
            if i:
                edit(0)
            spec = {
                "duration": t,
                "width": 2000,
                "n": 512,
                "dense": dense,
                "standby": fmt,
                "mode": "unit" if fmt == "unit" else "upper4Batch",
            }
            if timing:
                spec["leg"] = timing[0]
                if len(timing) == 3:
                    spec["near"], spec["cancel"] = timing[1:]
            with writer(rt, cmd, mapping, "e" + str(i)) as (state, same):
                send(
                    dict(
                        **spec,
                        order=order,
                        file=str(Path(temp) / f"{i}.sqlite"),
                        samples=[before, state["sample"]],
                    )
                )
                reader = {"file": file_quote, "pool": pooled, "same": same}[kind]
                result = observe(
                    send,
                    get,
                    fixture.lab.SKUS if fmt == "unit" else order,
                    reader,
                    serial if kind == "same" else concurrent,
                )
            case = dict(kind=kind, **spec, **state, **result)
            shop["cases"].append(case)
            print(
                swap,
                kind,
                fmt,
                t,
                dense,
                case["built"] - case["start"],
                [r[3] - r[2] for r in case["screen"]["runs"]],
                len(case["carts"]),
                flush=True,
            )
        shop["after"] = fixture.lab.sample(node, ids, rt)
        shop["negative"] = guard(ask, rt, cmd, mapping)
        shop["orders"] = ask("orders")["count"]
        return shop


def validate_frames(c):
    screen = c["screen"]
    require(not screen["late"] and not screen["remaining"])
    raw = c["sample"][2]
    base, special, minimum = raw["zones"]["63122"]
    allowed = {}
    for sku, price, _, member in raw["items"]:
        unit = int(price)
        fee = 0 if unit >= minimum else special if member else base
        if sku in c["carts"]:
            a, b, row = c["carts"][sku]
            require(c["begin"] <= a <= b and row == [sku, unit, unit + fee, fee])
        if unit + fee <= 10000:
            allowed[sku] = unit + fee
    require(len(allowed) == 4 and set(c["carts"]) <= set(fixture.lab.SKUS))
    writes = {}
    rejected = {
        k for k, v in c.get("transfers", {}).items() if v["status"] != "accepted"
    }
    for sku, text, at in screen["writes"]:
        require(
            sku in allowed
            and sku in c["carts"]
            and sku not in rejected
            and sku not in writes
        )
        require(text == f"{allowed[sku]:,}원" and 0 <= at < c["duration"])
        require(c["carts"][sku][1] <= c["start"] + at)
        writes[sku] = (text, at)
    for sku, text, a, b, count in screen["runs"]:
        require(sku in writes and count > 0 and 0 <= a <= b < c["duration"])
        expected, at = writes.pop(sku)
        require(text == expected and at <= a)


def check(data, design=TRIALS, plan=PLAN):
    require(data["plan"] == digest(plan))
    require([s["swap"] for s in data["stores"]] == [False, True])
    for shop in data["stores"]:
        require(shop["orders"] == 0 and len(shop["negative"]) == 3)
        for i, control in enumerate(shop["negative"]):
            require(control["guests"] == 0 and control["sample"][2] == shop["after"][2])
            if i < 2:
                require(
                    control["obsolete"] is None
                    and control["fresh"]["rows"][0][2] == str(10000 + i)
                )
        trials = design[::-1] if shop["swap"] else design
        for c, spec in zip(shop["cases"], trials, strict=True):
            require((c["duration"], c["kind"], c["standby"], c["dense"]) == spec[:4])
            require(c["sample"][2] == shop["after"][2])
            require(
                c["start"] == c["sample"][0]
                and c["until"] == c["start"] + c["duration"]
            )
            require(c["guests"] == (len(c["carts"]) if c["kind"] == "same" else 0))
            require(sum(c["outcomes"].values()) == sum(c["replay"].values()) == 512)
            require(set(c["replay"]) <= {"duplicate", "closed", "late"})
            validate_frames(c)
    return sum(len(s["cases"]) for s in data["stores"])


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", action="store_true")
    args = p.parse_args()
    if not args.measure:
        print(check(load()), "post-edit trials")
        return
    data = {"plan": digest(PLAN), "stores": [session(False), session(True)]}
    check(data)
    if OUT.exists():
        print("Repeat complete. Published observations retained.")
        return
    with OUT.open("x") as out:
        json.dump(data, out, separators=(",", ":"), ensure_ascii=False)
    print(digest(OUT))


if __name__ == "__main__":
    main()

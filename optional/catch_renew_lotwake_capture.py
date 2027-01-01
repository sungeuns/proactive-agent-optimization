"""Separate information from wake timing on four disposable, local screens."""

import gzip
import os
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack
from pathlib import Path

from tools import offerwatch_renew_lotwake_mcp as pipe

from . import catch_renew_lotkeep_capture as previous
from . import catch_renew_lotwake_kit as kit
from . import catch_renew_lotwake_store as store
from .catch_renew_cartbell_capture import ROOT, launch, need, now, old, read, wait

lab, send, cli, display = previous.lab, previous.send, previous.cli, previous.display
MARKET, MODES = kit.SCOPE, previous.MODES
PROBES = ("11", "12", "22", "21", "22", "11", "12", "21")
FILES = (
    "optional/catch_renew_lotwake_capture.py",
    "optional/catch_renew_lotwake_store.py",
    "research/catch-renew-lotwake-cutoff-plan.ko.md",
    "research/catch-renew-lotwake-plan.ko.md",
)


def sources():
    return (
        previous.sources()
        | {k: old.lab.digest((ROOT / k).read_bytes()) for k in FILES}
        | {"LotWake.pyz": old.lab.digest(kit.app())}
    )


def plan(mode):
    out = previous.plan(mode)
    for _, req in out:
        if req["rule"] == "other":
            req["orders"] += [list(map(int, code)) for code in PROBES]
    return out


def input_row(r):
    at = r["after"] // 1000
    probes = None
    if r["seller"]["product"] is None:
        # Worker 0's first 21 is held out. The two other 21s use workers 1 and 2.
        carts = {p: [] for p in PROBES}
        for p, b in zip(PROBES, r["carts"][1:], strict=True):
            carts[p].append(
                {k: v for k, v in b.items() if k not in ("cartStart", "cartEnd")}
            )
        probes = {"observed": at, "scope": MARKET, "carts": carts}
    return {"local": r["seller"], "observed": at, "probes": probes}


def resolve(app, seller, device, mode, due, fd):
    cause = pipe.wait_until(due, fd)
    begin = now()
    with pipe.server(app, seller, MARKET) as conn:
        packet = conn.read(MARKET)
    got = now()
    decision = cli(
        app, "reader", device, data={"now": got // 1000, "packet": packet, "cancel": []}
    )
    return {
        "mode": mode,
        "reason": cause,
        "begin": begin,
        "packet": packet,
        "traffic": conn.traffic,
        "got": got,
        "returned": now(),
        "decision": decision,
    }


def run(mode, shop, screen, folder):
    app = folder / "LotWake.pyz"
    app.write_bytes(kit.app())
    start = now()
    send(screen, start)
    rows = []
    reverse = lab.reverse(mode)
    order = [1, 0] if reverse else [0, 1]
    with ThreadPoolExecutor(max_workers=2) as pool:
        for j, (step, req) in enumerate(plan(mode)):
            i = j % 4
            if i == 0:
                merchant = folder / f"s{j}.db"
                devices = [folder / f"w{j}-{t}.db" for t in range(2)]
                cli(app, "new-seller", merchant, "shop", "OW-Q", "OW-S", "local1")
                for device in devices:
                    cli(app, "new-reader", device, "local1", "0", data=kit.CONFIG)
            if step[2]:
                wait(rows[-1]["store"]["after"] + step[2] * 1000)
            row = {"request": req, "step": step, "ask": now()}
            send(shop, req)
            r = row["store"] = read(shop)
            row["received"] = now()
            row["seller"] = cli(app, "seller", merchant, data=input_row(r))
            row["committed"] = now()
            if i == 2:
                row["expires"] = r["after"] // 1000 + 1240
            if i != 1:
                # Resume is allowed for every scenario, including no opportunity.
                # Both arms wait for the common source. The hint carries no data.
                due = r["after"] + (step[1] * 1000 if i == 2 else 0)
                reader, writer = os.pipe()
                try:
                    row["signal"] = now()
                    os.write(writer, b"R")
                    futures = [
                        pool.submit(
                            resolve,
                            app,
                            merchant,
                            devices[t],
                            t,
                            due,
                            reader if t and i == 2 else None,
                        )
                        for t in order
                    ]
                    row["reads"] = []
                    for f in as_completed(futures):
                        item = f.result()
                        row["reads"].append(item)
                        arm = item["mode"]
                        if i == 0:
                            continue
                        indices = [arm * 2 + v for v in order]
                        if i == 2:
                            form = not previous.eligibility(
                                rows[-2]["store"]
                            ) and previous.eligibility(r)
                            structured = bool(item["decision"]["changed"])
                            item["predictions"] = [form, structured]
                            item["decided"] = now()
                            item["gate"] = pipe.wake.due(
                                item["decided"] // 1000, row["expires"]
                            )
                            for idx in indices:
                                if (
                                    item["predictions"][idx % 2]
                                    and item["gate"]["show"]
                                ):
                                    send(screen, [idx + 1, 292000, j, now()])
                finally:
                    os.close(reader)
                    os.close(writer)
            if i == 2:
                # The end is declared before any private decision and is common to all four.
                wait((row["expires"] - 40) * 1000)
                for result in row["reads"]:
                    if result["gate"]["show"]:
                        for v in order:
                            if result["predictions"][v]:
                                send(
                                    screen,
                                    ["close", result["mode"] * 2 + v + 1, j, now()],
                                )
            if i == 3:
                time.sleep(0.16)
            rows.append(row)
            if (j + 1) % 24 == 0:
                print(
                    mode,
                    j + 1,
                    "observations",
                    round((now() - start) / 1e6, 1),
                    flush=True,
                )
    send(screen, ["end"])
    samples = read(screen)
    send(screen, 0)
    return rows, {"start": start, "end": now(), **samples}


def path(mode):
    need(mode in MODES)
    return ROOT / f"results/measured/catch-renew-lotwake-cutoff-{mode}.json.gz"


def measure(mode):
    before = sources()
    with ExitStack() as ctx:
        folder = Path(
            ctx.enter_context(tempfile.TemporaryDirectory(dir=ROOT / "artifacts"))
        ).resolve()
        screen = ctx.enter_context(launch(display(folder), {}))
        shop = ctx.enter_context(
            launch(store.command(lab.reverse(mode)), {"PATH": "/usr/bin:/bin"})
        )
        setup_info = read(shop)
        templates = read(screen)
        rows, samples = run(mode, shop, screen, folder)
        shop.stdin.write(b"close\n")
        shop.stdin.flush()
        close = read(shop)
    old.exact(before, sources())
    return {
        "mode": mode,
        "setup": setup_info,
        "sources": before,
        "templates": templates,
        "rows": rows,
        "trial": {"stream": samples},
        "close": close,
    }


if __name__ == "__main__":
    for mode in sys.argv[1:]:
        target = path(mode)
        need(not target.exists())
        doc = measure(mode)
        print(len(doc["trial"]["stream"]["frames"]), "frames")
        if mode == "probe":
            print(
                [
                    [
                        x["mode"],
                        x["reason"],
                        x["predictions"],
                        (x["returned"] - r["store"]["after"]) // 1000,
                    ]
                    for r in doc["rows"]
                    for x in r.get("reads", [])
                    if "predictions" in x
                ]
            )
        else:
            raw = gzip.compress(old.lab.canonical(doc), mtime=0)
            with target.open("xb") as f:
                f.write(raw)
            print(mode, old.lab.digest(raw))

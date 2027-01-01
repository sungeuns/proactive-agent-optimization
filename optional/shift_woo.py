"""Measure the local WooCommerce and Google mapper through the normal save path."""

import argparse
import hashlib
import json
import statistics
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import launch_kit
from tools.sale_times import require

from . import shift_store

OUT = launch_kit.ROOT / "results/shift-woo.json"
PLUGIN = shift_store.PLUGIN
ROLE = "if ($role==='shift_store') {require __DIR__.'/shift.php';exit(1);}\n"


@contextmanager
def fixture(folder, cart):
    native = shift_store.launch_store.agenda_store.live.b.native
    original = native.runtime.store
    request = None

    @contextmanager
    def capture(*a, **kw):
        nonlocal request
        with original(*a, **kw) as request:
            yield request

    with (
        patch.object(native, "ROLE", native.ROLE + ROLE),
        patch.object(native.runtime, "store", capture),
        shift_store.store(PLUGIN, cart, folder) as group,
    ):
        yield request, group[1]


def run():
    with tempfile.TemporaryDirectory(dir="/tmp") as work:
        root = Path(work)
        folder = root / "hints"
        folder.mkdir(mode=0o700)
        dest = folder / "11.json"
        cart = root / "cart.php"
        cart.write_bytes(launch_kit.cart_only())
        with fixture(folder, cart) as (ask, change):

            def read():
                return json.loads(dest.read_bytes())

            change()
            require(not dest.exists())
            start = int(time.time()) + 3
            first = change(start, start + 3)
            original = read()
            jobs = []
            for kind, epoch in (("start", start), ("end", start + 3)):
                time.sleep(max(0, epoch - time.time() + 0.05))
                jobs.append({"result": change(job=kind), "record": read()})
            cases = []
            for mode in (
                "burst",
                "timing",
                "mapper",
                "batch",
                "guest",
                "missing",
                "site",
                "origin",
                "delete",
            ):
                if mode in ("guest", "missing", "site", "origin", "delete"):
                    now = int(time.time())
                    change(now + 30, now + 110)
                    held = read()
                    require(held["start"] == now + 30)
                else:
                    held = None
                result = ask("shift_store", mode=mode, start=int(time.time()) + 300)
                result["prior"] = held
                cases.append(result)
                print(
                    mode,
                    len(result["rows"]),
                    [
                        (r["label"], r["mapper"], r["record"]["start"] is not None)
                        for r in result["rows"]
                        if r["label"] not in {"on", "off", "restore"}
                    ],
                    flush=True,
                )
            require(list(folder.iterdir()) == [dest])
            return {
                "plugin": hashlib.sha256(PLUGIN.read_bytes()).hexdigest(),
                "versions": ask("versions"),
                "mapper": shift_store.launch_store.feed_export.VERSION,
                "first": first,
                "initial": original,
                "jobs": jobs,
                "cases": cases,
            }


def packet(record):
    require(
        set(record)
        == {"product", "origin", "sku", "format", "revision", "saved_ms", "start"}
    )
    require(
        record["format"] == "offerwatch-shift-1"
        and record["origin"] == "https://offerwatch.invalid"
    )
    require(record["product"] == 11 and record["sku"] == "LEAD-B")
    require(type(record["revision"]) is int and record["revision"] > 0)
    require(type(record["saved_ms"]) is int and record["saved_ms"] > 0)
    start = record["start"]
    require(
        start is None
        or type(start) is int
        and record["saved_ms"] < 1000 * start <= record["saved_ms"] + 30 * 86400000
    )
    return record


def check_metadata(data):
    require(data["plugin"] == hashlib.sha256(PLUGIN.read_bytes()).hexdigest())
    require(
        data["versions"]["wordpress"] == "7.2"
        and data["versions"]["woocommerce"] == "11.4.1"
    )
    require(
        data["versions"]["timezone"] == "Asia/Seoul"
        and data["mapper"] == shift_store.launch_store.feed_export.VERSION
    )


def verify(data):
    check_metadata(data)
    previous = packet(data["initial"])
    require(
        previous["revision"] == 1
        and data["first"]
        == {"jobs": [previous["start"], previous["start"] + 3], "regular": 111000}
    )
    for i, job in enumerate(data["jobs"]):
        require(job["record"] == previous)
        require(
            job["result"]
            == {
                "edge": ("start", "end")[i],
                "due": data["first"]["jobs"][i],
                "updates": 1,
                "was": (111000, 97500)[i],
                "saved": (97500, 111000)[i],
                "signals": [],
            }
        )
    require(len(data["jobs"]) == 2)
    filters = [
        "identity",
        "link",
        "both",
        "price",
        "amount",
        "currency",
        "gtins",
        "group",
        "embargo",
        "end",
        "start",
        "availability",
        "failure",
    ]
    other = ["guest", "missing", "site", "origin", "delete"]
    expected = {
        "burst": ["burst"] * 7,
        "timing": ["on", "off", "off", "on"] * 21,
        "mapper": [v for k in filters for v in ("restore", k)],
        "batch": ["restore"]
        + [
            v
            for k in [
                "gtin",
                "sku",
                "draft",
                "hidden",
                "stock",
                "open",
                "cancel",
                "unlisted",
                "password",
                "trash",
            ]
            for v in ("restore", k)
        ],
        **{k: [k] for k in other},
    }
    require([case["mode"] for case in data["cases"]] == list(expected))
    clocks = set()
    timings = {"on": [], "off": []}
    withdrawals = changes = observed = 0
    for case in data["cases"]:
        mode = case["mode"]
        rows = case["rows"]
        require([r["label"] for r in rows] == expected[mode])
        # Restoring the item after the isolated trash test also invokes the mapper.
        require(
            case["calls"] == 0
            and case["mapped"] == sum(r["mapper"] for r in rows) + int(mode == "batch")
        )
        if mode in other:
            prior = packet(case["prior"])
            # wp_untrash_post() also ran between the trash fixture and the next setup.
            require(
                prior["start"] is not None
                and prior["revision"] == previous["revision"] + 1 + int(mode == "guest")
                and prior["saved_ms"] >= previous["saved_ms"]
            )
            previous = prior
        else:
            require(case["prior"] is None)
        if mode == "burst":
            require(
                [r["start"] - rows[0]["start"] for r in rows] == [0, 0, 40, 10, 0, 0, 3]
            )
        else:
            require(
                [r["start"] for r in rows]
                == list(range(rows[0]["start"], rows[0]["start"] + len(rows)))
            )
        for row in rows:
            observed += 1
            label = row["label"]
            rec = packet(row["record"])
            require(
                row["mode"] == 0o600
                and row["bytes"]
                == len(json.dumps(rec, separators=(",", ":")).encode()) + 1
            )
            require(
                row["elapsed_ns"] > 0
                and abs(row["ended"] - row["began"] - row["elapsed_ns"] / 1e6) < 2
            )
            require(
                row["mapper"]
                == int(label in {"burst", "on", "restore", "gtin"} or label in filters)
            )
            if mode == "burst":
                clocks.add(rec["saved_ms"] // 1000)
            if mode == "timing":
                timings[label].append(row["elapsed_ns"] / 1e6)
            target = (
                previous["start"]
                if label in ("off", "unlisted")
                else row["start"]
                if label in ("burst", "on", "restore", "gtin")
                else None
            )
            require(rec["start"] == target)
            if target == previous["start"]:
                require(rec == previous)
            else:
                changes += 1
                require(
                    rec["revision"] == previous["revision"] + 1
                    and row["began"] <= rec["saved_ms"] <= row["ended"]
                )
                require(rec["saved_ms"] >= previous["saved_ms"])
                if target is None:
                    withdrawals += 1
            previous = rec
    require(withdrawals == 26 and len(clocks) == 1)
    on, off = timings["on"][2:], timings["off"][2:]
    return {
        "samples": observed,
        "changed": changes,
        "withdrawn": withdrawals,
        "pairs": len(on),
        "off_ms": statistics.median(off),
        "on_ms": statistics.median(on),
        "paired_delta_ms": statistics.median(
            a - b for a, b in zip(on, off, strict=True)
        ),
        "on_slower": sum(a > b for a, b in zip(on, off, strict=True)),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        data = run()
        verify(data)
        OUT.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    print(verify(json.loads(OUT.read_bytes())))

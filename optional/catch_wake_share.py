"""Measure public MCP traffic for 16 private watches sharing one local catalogue."""

import argparse
import inspect
import io
import json
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from itertools import pairwise
from pathlib import Path
from zipfile import ZipFile, ZipInfo

from tools import offerwatch_catch_wake as wake
from tools import offerwatch_catch_wake_client as wire
from tools import offerwatch_catch_wake_mcp as server
from tools.sale_times import unique

from .catch_kit import finish_app
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-wake-share.json"
PLAN = ROOT / "research/catch-wake-share-plan.ko.md"
PLAN_SHA = "aa28f6601a5bfca9843a9411c29e23a1694e5e30b5d4ab51cdf699418af924c0"
PIN = "3e921b7ba33f6d412da82273b415637e5336848e06c9421f13ff2560086c5cdd"
COUNTS = (16, 4, 1)
WATCHES = 16
SERIES = "Store"


def app():
    with ZipFile(io.BytesIO(finish_app())) as original:
        files = {key: original.read(key) for key in original.namelist()}
    files["tools/offerwatch_catch_wake_mcp.py"] = Path(server.__file__).read_bytes()
    files["__main__.py"] = b"from tools.offerwatch_catch_wake_mcp import run\nrun()\n"
    out = io.BytesIO()
    with ZipFile(out, "w") as z:
        for key, data in sorted(files.items()):
            z.writestr(ZipInfo(key), data)
    return out.getvalue()


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    raw = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(raw.count(marker) == 1)
    return {
        "script": digest(raw.replace(marker, b"PIN = " + bytes([34, 34]))),
        "plan": PLAN_SHA,
        "app": digest(app()),
        "client": digest(Path(wire.__file__).read_bytes()),
        "worker": {
            fn.__name__: digest(inspect.getsource(fn).encode())
            for fn in (
                wake.Snapshot,
                wake.consume,
                wake.advance,
                wake.post,
                wake.millis,
            )
        },
    }


def sku(i):
    return f"ITEM{i:03d}"


def board(t):
    prices = {sku(i): 90000 + i for i in range(128)}
    if t:
        for i in range(WATCHES):
            if t == 1 or (t == 2 and i >= 8) or (t == 3 and i == 13):
                prices[sku(i)] = 120000 + i
    if t == 3:
        del prices[sku(14)]
    return prices


def feed(stamps):
    tables = [[stamp // 1000, board(t)] for t, stamp in enumerate(stamps)]
    return b"".join(
        wake.ring.pages.publish(SERIES, tables[max(i - 1, 0) : i + 1]) + b"\n"
        for i in range(len(tables))
    )


def wire_cost(t, raw, end):
    """Rebuild both directions from the line protocol, including setup and LF."""
    sent = received = 0

    def rpc(key, method, params, result):
        nonlocal sent, received
        sent += len(
            canonical({"jsonrpc": "2.0", "id": key, "method": method, "params": params})
        )
        received += len(canonical({"jsonrpc": "2.0", "id": key, "result": result}))

    if not t:
        rpc(
            1,
            "initialize",
            {
                "protocolVersion": "2025-11-25",
                "clientInfo": {"name": "offerwatch-device", "version": "1"},
                "capabilities": {},
            },
            {
                "protocolVersion": "2025-11-25",
                "capabilities": {"resources": {"subscribe": True}},
                "serverInfo": {"name": "offerwatch-pages", "version": "0.1.0"},
            },
        )
        sent += len(
            canonical({"jsonrpc": "2.0", "method": "notifications/initialized"})
        )
        rpc(2, "resources/subscribe", {"uri": wire.source.LATEST}, {})
    else:
        received += len(canonical(wire.NOTICE))
    meta = wake.encode(
        {
            "series": SERIES,
            "end": end,
            "lines": t + 1,
            "bytes": len(raw),
            "sha256": digest(raw),
        }
    )
    for offset in range(3):
        journal = offset == 1
        uri = wire.source.JOURNAL if journal else wire.source.LATEST
        item = {
            "uri": uri,
            "mimeType": "application/x-ndjson" if journal else "application/json",
            "text": (raw if journal else meta).decode("ascii"),
        }
        rpc(3 + 3 * t + offset, "resources/read", {"uri": uri}, {"contents": [item]})
    return {
        "sent_bytes": sent,
        "received_bytes": received,
        "signals": int(t > 0),
        "metadata": 2,
        "journals": 1,
    }


def visit(group, t, raw, end):
    """All clients finish this observation before the next seller update."""
    client = group["client"]
    until = time.monotonic() + 10
    if t:
        need(client.wait(until))
    _, actual, body = client.pair(until)
    need(body == raw and actual == end)
    snap = wake.Snapshot(SERIES, end, body)
    replies = {}
    for i, path in list(group["devices"].items()):
        item = wake.consume(path, snap)
        status = item["status"]
        if status == "fetch":
            need(item["end"] == end)
            replies[str(i)] = [status, item["claimed_ms"]]
        else:
            exact(item, wake.view(status))
            replies[str(i)] = [status]
        if status not in ("waiting", "too_late"):
            del group["devices"][i]
    stats = {k: value - group["before"].get(k, 0) for k, value in client.stats.items()}
    group["before"] = client.stats.copy()
    return {"bytes_and_reads": stats, "decisions": replies}


def register(root):
    dbs = {}
    stop = wake.millis() // 1000 + 180
    for count in COUNTS:
        devices = []
        for index in range(WATCHES):
            path = root / f"watch-{count}-{index}.db"
            watch = {"series": SERIES, "sku": sku(index), "cap": 100000, "stop": stop}
            exact(
                wake.device.handle(path, ["arm", wake.millis()], watch),
                wake.view("armed"),
            )
            devices.append(path)
        dbs[count] = devices
    return dbs


def trial(folder):
    feed_path = folder / "store.jsonl"
    bundle = folder / "server.pyz"
    bundle.write_bytes(app())
    dbs = register(folder)
    stamps = []
    groups = []
    ticks = []
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=sum(COUNTS)) as pool:
        for t in range(4):
            # A real device enrollment must precede the opening second.
            time.sleep((1010 - wake.millis() % 1000) / 1000)
            submission = wake.post(SERIES, feed_path, board(t))
            stamps.append(submission["observed_ms"])
            end = submission["end"]
            raw = feed(stamps)
            need(raw == feed_path.read_bytes())
            if not t:
                for count in COUNTS:
                    width = WATCHES // count
                    for start in range(0, WATCHES, width):
                        holder = stack.enter_context(ExitStack())
                        client = holder.enter_context(
                            wire.connect(
                                SERIES, feed_path, time.monotonic() + 10, app=bundle
                            )
                        )
                        devices = {
                            i: dbs[count][i] for i in range(start, start + width)
                        }
                        groups.append(
                            {
                                "client": client,
                                "devices": devices,
                                "holder": holder,
                                "count": count,
                                "before": {},
                            }
                        )
            active = [g for g in groups if g["devices"]]
            jobs = [pool.submit(visit, g, t, raw, end) for g in active]
            result = {str(n): [] for n in COUNTS}
            for group, job in zip(active, jobs, strict=True):
                result[str(group["count"])].append(job.result())
                if not group["devices"]:
                    group["holder"].close()
            ticks.append(result)
            if t == 1:
                # Workers learn this independently committed withdrawal on
                # their next notice, as in a long-lived foreground listener.
                for files in dbs.values():
                    exact(
                        wake.device.handle(files[15], ["withdraw"]),
                        wake.view("withdrawn"),
                    )
    # Re-open each DB and retry the final bytes separately from any connection.
    snap = wake.Snapshot(SERIES, end, raw)
    repeated = {
        str(n): [wake.consume(path, snap)["status"] for path in files]
        for n, files in dbs.items()
    }
    return {"published_ms": stamps, "ticks": ticks, "repeated": repeated}


def audit(example, count):
    stamps = example["published_ms"]
    key = str(count)
    need(len(stamps) == len(example["ticks"]) == 4)
    need(all(type(v) is int and v > 0 for v in stamps))
    need(all(a // 1000 < b // 1000 for a, b in pairwise(stamps)))
    width = WATCHES // count
    groups = [list(range(i, i + width)) for i in range(0, WATCHES, width)]
    finished = {}
    summary = {
        "sent_bytes": 0,
        "received_bytes": 0,
        "first_three_bytes": 0,
        "signals": 0,
        "metadata": 0,
        "journals": 0,
        "late": 0,
        "claim_latency_ms": [],
    }
    for t, tick in enumerate(example["ticks"]):
        exact(sorted(tick), sorted(map(str, COUNTS)))
        expected = wire_cost(t, feed(stamps[: t + 1]), stamps[t] // 1000)
        remaining = []
        for indexes, group in zip(groups, tick[key], strict=True):
            exact(group["bytes_and_reads"], expected)
            for name, v in expected.items():
                summary[name] += v
            if t < 3:
                summary["first_three_bytes"] += (
                    expected["sent_bytes"] + expected["received_bytes"]
                )
            replies = group["decisions"]
            exact(sorted(replies), sorted(map(str, indexes)))
            for i in indexes:
                response = replies[str(i)]
                if t >= 2 and i == 15:
                    exact(response, ["withdrawn"])
                    finished[i] = "withdrawn"
                elif (t == 2 and i < 8) or (t == 3 and i < 13):
                    if response == ["too_late"]:
                        summary["late"] += 1
                    else:
                        status, now = response
                        need(status == "fetch" and type(now) is int)
                        need(
                            stamps[t]
                            <= now
                            < stamps[t] // 1000 * 1000
                            + wake.device.WINDOW
                            - wake.device.RESERVE
                        )
                        summary["claim_latency_ms"].append(now - stamps[t])
                        # A watch claimed at tick two is no longer listening.
                        # A later restart sees a newer version at tick three,
                        # cancelling that old, unverified claim.
                        finished[i] = "changed" if t == 2 else "claimed"
                else:
                    exact(response, ["waiting"])
            live = [i for i in indexes if i not in finished]
            if live:
                remaining.append(live)
        groups = remaining
    expected = [
        finished.get(i, "too_late" if i < 13 else "waiting") for i in range(WATCHES)
    ]
    exact(example["repeated"][key], expected)
    summary["bytes"] = summary["sent_bytes"] + summary["received_bytes"]
    return summary


def check(data):
    exact(data["sources"], sources())
    need(len(data["trials"]) == 3)
    for trial_data in data["trials"]:
        exact(trial_data["summary"], {str(c): audit(trial_data, c) for c in COUNTS})
    return data


def measure():
    data = {"sources": sources(), "trials": []}
    for _ in range(3):
        with tempfile.TemporaryDirectory() as folder:
            sample = trial(Path(folder).resolve())
        sample["summary"] = {str(c): audit(sample, c) for c in COUNTS}
        data["trials"].append(sample)
    return check(data)


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--measure", action="store_true")
    modes.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        doc = measure()
        with FILE.open("xb") as file:
            file.write(canonical(doc))
        print(digest(FILE.read_bytes()))
    else:
        doc = read()
        if args.replay:
            doc = measure()
    for item in doc["trials"]:
        for name, row in item["summary"].items():
            print(
                name,
                row["bytes"],
                row["signals"],
                len(row["claim_latency_ms"]),
                row["late"],
            )

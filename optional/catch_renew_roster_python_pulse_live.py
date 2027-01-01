"""Paired SKU experiment on one actual subscribed file per protocol."""

import asyncio
import contextlib
import json
import platform
import random
import subprocess
import sys
import tempfile
import time
from importlib.metadata import version
from pathlib import Path

from . import catch_renew_roster_python_live as base

need, now = base.need, base.now
PULSES = (0, 10, 40, 80, 125, 220)
SEED = 20261230


def design():
    rng = random.Random(SEED)
    for _ in range(5):
        for ms in rng.sample(PULSES, len(PULSES)):
            yield ms, rng.randrange(100)


def names(i):
    return [f"F{i:02d}{c}" for c in ("ABCD" if i % 2 == 0 else "BACD")]


def body(items):
    return (
        base.HEADER
        + "\n"
        + "".join(
            f"Demo,{sku},04524,{rev},{at},{unit},{fee},{stock},{end}\n"
            for sku in sorted(items)
            for rev, at, unit, fee, stock, end in items[sku]
        )
    )


def install(target, rows):
    base.replace(target, body(rows))
    return time.monotonic_ns()


async def get(client, notices, reads, wait):
    from mcp.shared.exceptions import MCPError

    events = []
    if wait:
        with contextlib.suppress(TimeoutError):
            events.append(await asyncio.wait_for(notices.get(), 1.0))
    while not notices.empty():
        events.append(notices.get_nowait())
    need(None not in events)
    read = now()
    try:
        response = await client.read_resource(base.URI)
        (part,) = response.contents
        need(part.uri == base.URI and part.mime_type == "application/json")
        doc = json.loads(part.text, object_pairs_hook=base.unique)
        checks = doc["items"]
        need(doc == {"status": "check" if checks else "empty", "items": checks})
        candidates = []
        for x in checks:
            need(
                x
                == {
                    "sku": x["sku"],
                    "revision": 3,
                    "total": 100000,
                    "until": x["until"],
                }
            )
            candidates.append([x["sku"], x["until"]])
    except MCPError as exc:
        need(exc.code == -32603)
        candidates = None
    reads.append([events, read, now(), candidates])
    return {r[0] for r in candidates} if candidates is not None else None


def enroll(runner, db, price, limits, folder):
    subprocess.run(
        [*runner, "enroll", db, price, limits, "--consent"],
        cwd=folder,
        env={},
        stdout=subprocess.PIPE,
        check=True,
        timeout=5,
    )


async def study(app, folder, protocol):
    db, price, limits = (folder / f for f in ("device.db", "sheet.csv", "limits.csv"))
    first = now()
    end = first + 45000
    rows = {
        sku: [[1, first - 1000, 95000, 4000, 1, end]]
        for i in range(30)
        for sku in names(i)
    }
    limits.write_text(
        "sku,budget_krw\n" + "".join(f"{k},100000\n" for k in sorted(rows))
    )
    limits.chmod(0o600)
    install(price, rows)
    runner = [sys.executable, *base.FLAGS, str(app)]
    enroll(runner, db, price, limits, folder)
    command = [*runner, "mcp", str(db), str(price)]
    notices = asyncio.Queue()
    trial = {
        "protocol": protocol,
        "first": first,
        "initial": [],
        "cases": [],
        "last": [],
    }
    async with base.listen(command, folder, protocol, notices) as client:
        need(await get(client, notices, trial["initial"], False) == set())
        for i, (target, pause) in enumerate(design()):
            await asyncio.sleep(pause / 1000)
            current, history, held, cheap = skus = names(i)
            second = now() - 1
            for sku in skus:
                rows[sku] = [
                    [2, second, 96000, 4000 + int(sku != cheap), int(sku != held), end]
                ]
            start = install(price, rows)
            if target:
                await asyncio.sleep(target / 1000)
            third = now()
            need(second < third)
            for sku in skus:
                if sku == current:
                    rows[sku] = []
                rows[sku].append([3, third, 96000, 4000, 1, end])
            duration = install(price, rows) - start
            reads = []
            found = await get(client, notices, reads, True)
            if found is None or history not in found:
                await asyncio.sleep(0.25)
                await get(client, notices, reads, False)
            trial["cases"].append(
                {
                    "ms": target,
                    "pause": pause,
                    "second": second,
                    "third": third,
                    "ns": duration,
                    "reads": reads,
                }
            )
        await asyncio.sleep(0.25)
        await get(client, notices, trial["last"], False)
    need(not notices.qsize() and now() - first < 30000)
    return trial


async def measure(app):
    need(version("mcp") == version("mcp-types") == "2.4.1")
    data = {
        "app": base.sha(app),
        "base": base.sha(Path(base.__file__)),
        "client": base.sha(Path(__file__)),
        "plan": base.sha(
            base.ROOT / "research/catch-renew-roster-python-pulse-plan.ko.md"
        ),
        "python": platform.python_version(),
        "sdk": version("mcp"),
        "trials": [],
    }
    for protocol in base.PINS:
        with tempfile.TemporaryDirectory() as home:
            data["trials"].append(await study(app, Path(home).resolve(), protocol))
    need(data["app"] == base.sha(app))
    return data


if __name__ == "__main__":
    default = base.ROOT / "artifacts/OfferWatch-Roster.pyz"
    app = Path(sys.argv[1]) if sys.argv[1:] else default
    print(
        json.dumps(
            asyncio.run(measure(app.resolve(strict=True))), separators=(",", ":")
        )
    )

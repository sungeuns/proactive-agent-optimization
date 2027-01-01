"""A second, unmodified MCP client. Use local fixtures only and print the trial."""

import asyncio
import contextlib
import hashlib
import json
import platform
import subprocess
import sys
import tempfile
import time
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
URI = "offerwatch://local/cart-checks"
PINS = ("2025-11-25", "2026-07-28")
HEADER = "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms"
FLAGS = ["-I", "-B", "-S"]


def need(ok):
    if not ok:
        raise ValueError("roster Python probe failed")


def now():
    return time.time_ns() // 1_000_000


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace(path, data):
    fresh = path.with_suffix(".next")
    fresh.write_text(data, encoding="ascii")
    fresh.replace(path)


def csv(rows):
    return (
        HEADER
        + "\n"
        + "".join(
            f"Demo,{sku},04524,{v},{at},{price},{fee},1,{end}\n"
            for sku in sorted(rows)
            for v, at, price, fee, end in rows[sku]
        )
    )


def unique(pairs):
    result = dict(pairs)
    need(len(pairs) == len(result))
    return result


@contextlib.asynccontextmanager
async def listen(command, folder, protocol, notices):
    from mcp.client import Client
    from mcp.client.stdio import StdioServerParameters
    from mcp.client.subscriptions import ResourceUpdated
    from mcp_types import ResourceUpdatedNotification

    modern = protocol == PINS[1]

    async def receive(msg):
        if not modern:
            ok = isinstance(msg, ResourceUpdatedNotification) and msg.params.uri == URI
            notices.put_nowait(now() if ok else None)

    async def pump(stream):
        async for event in stream:
            ok = isinstance(event, ResourceUpdated) and event.uri == URI
            notices.put_nowait(now() if ok else None)
        notices.put_nowait(None)

    ch = StdioServerParameters(command=command[0], args=command[1:], cwd=folder, env={})
    mode = "auto" if modern else "legacy"
    async with Client(
        ch, mode=mode, message_handler=receive, read_timeout_seconds=4
    ) as client:
        need(client.protocol_version == protocol)
        resources = (await client.list_resources()).resources
        need([(r.uri, r.mime_type) for r in resources] == [(URI, "application/json")])
        if modern:
            async with client.listen(resource_subscriptions=[URI]) as stream:
                need(stream.honored.resource_subscriptions == [URI])
                task = asyncio.create_task(pump(stream))
                try:
                    yield client
                finally:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
        else:
            await client.subscribe_resource(URI)
            try:
                yield client
            finally:
                await client.unsubscribe_resource(URI)


async def read(client, record, name, notices, since, *, wait=0, idle=0):
    from mcp.shared.exceptions import MCPError

    events = []
    if wait:
        with contextlib.suppress(TimeoutError):
            events.append(await asyncio.wait_for(notices.get(), wait))
    if idle:
        await asyncio.sleep(idle)
    while not notices.empty():
        events.append(notices.get_nowait())
    need(None not in events)
    start = now()
    try:
        response = await client.read_resource(URI)
        (part,) = response.contents
        need(part.uri == URI and part.mime_type == "application/json")
        body = json.loads(part.text, object_pairs_hook=unique)
    except MCPError as exc:
        body = {"error": exc.code}
    end = now()
    record.append(
        {
            "name": name,
            "since": since,
            "events": events,
            "read": start,
            "done": end,
            "body": body,
        }
    )
    print(name, events, body, file=sys.stderr, flush=True)


async def study(app, folder, protocol):
    price, db, limits = (
        folder / name for name in ("sheet.csv", "device.db", "limits.csv")
    )
    limits.write_text("sku,budget_krw\nA,100000\nB,99000\nC,102000\n")
    limits.chmod(0o600)
    base = now()
    end = base + 45000
    rows = {
        s: [[1, base - 1000, u, 4000, end]]
        for s, u in zip("ABCD", [95000, 96000, 97000, 98000], strict=True)
    }
    replace(price, csv(rows))
    runner = [sys.executable, *FLAGS, str(app)]

    def run(*args):
        subprocess.run(
            [*runner, *args],
            cwd=folder,
            env={},
            stdout=subprocess.PIPE,
            check=True,
            timeout=5,
        )

    run("enroll", db, price, limits, "--consent")
    command = [*runner, "mcp", str(db), str(price)]
    notices = asyncio.Queue()
    trial = {"protocol": protocol, "base": base, "steps": []}
    steps = trial["steps"]
    async with listen(command, folder, protocol, notices) as client:
        await read(client, steps, "start", notices, base)

        async def act(name, data=None, *, quiet=False):
            since = now()
            if name == "revoke":
                run("revoke", db, "A")
            else:
                replace(price, csv(rows) if data is None else data)
            await read(
                client,
                steps,
                name,
                notices,
                since,
                wait=0 if quiet else 1.6,
                idle=0.43 if quiet else 0.21,
            )

        third = now()
        trial["third"] = third
        rows["A"].append([3, third, 96000, 4000, end])
        rows["B"].append([3, third, 95000, 4000, end])
        await act("gap")
        rows["A"].insert(1, [2, third - 1, 96000, 4001, end])
        await act("backfill")
        rows["D"].append([2, now(), 97000, 4000, end])
        await act("unwatched", quiet=True)
        await act("absent", csv({k: v for k, v in rows.items() if k != "A"}))
        await act("restored")
        await act("broken", HEADER + "\nDemo,A,04524,NaN\n")
        await act("recovered")
        rows["B"].append([4, now(), 95000, 4001, end])
        await act("fee")
        await act("revoke")
    need(not notices.qsize())
    offline = now()
    deadline = offline + 2750
    rows["C"].extend(
        [[2, offline - 1, 98000, 4001, end], [3, offline, 98000, 4000, deadline]]
    )
    text = csv(rows)
    replace(price, text)
    stamp = price.stat()
    async with listen(command, folder, protocol, notices) as client:
        await read(client, steps, "restart", notices, offline)
        published = steps[-1]["done"]
        await asyncio.sleep(max(0, deadline + 410 - now()) / 1000)
        await read(client, steps, "expiry", notices, published)
    need(
        not notices.qsize()
        and price.stat().st_mtime_ns == stamp.st_mtime_ns
        and price.read_text() == text
    )
    return trial


async def measure(app):
    need(version("mcp") == version("mcp-types") == "2.4.1")
    data = {
        "app": sha(app),
        "client": sha(Path(__file__)),
        "plan": sha(ROOT / "research/catch-renew-roster-python-plan.ko.md"),
        "python": platform.python_version(),
        "sdk": version("mcp"),
        "trials": [],
    }
    for protocol in PINS:
        with tempfile.TemporaryDirectory() as home:
            data["trials"].append(await study(app, Path(home).resolve(), protocol))
    need(data["app"] == sha(app))
    return data


if __name__ == "__main__":
    default = ROOT / "artifacts/OfferWatch-Roster.pyz"
    app = Path(sys.argv[1]) if sys.argv[1:] else default
    print(
        json.dumps(
            asyncio.run(measure(app.resolve(strict=True))), separators=(",", ":")
        )
    )

"""Local seller catalog -> Node MCP server -> Python inbox, using two official SDKs."""

import argparse
import asyncio
import json
import shutil
import tempfile
import time
from datetime import datetime, timedelta, timezone
from importlib.metadata import version
from pathlib import Path

from pao.core import MERCHANT, Agent, check_offer, integer, iso, require
from tools.prepare_catalog import prepare

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "optional/stream/catalog-server.cjs"
REPORT = ROOT / "results/catalog-bridge.json"
FIELDS = {"sku", "currency", "status", "version", "observed_at", "valid_until", "total"}
WITHHELD = ("invalid", "unknown", "expired", "sold_out", "stale")


def now():
    return int(time.time())


def project(result, sku, currency, received):
    """Consume a public reply from the preconfigured single merchant only."""
    require(type(result) is dict and set(result) == FIELDS)
    require(currency in ("USD", "KRW") and integer(received))
    require(result["sku"] == sku and result["currency"] == currency)
    if result["status"] != "ready":
        require(result["status"] in WITHHELD and result["total"] is None)
        return None
    observed, end = result["observed_at"], result["valid_until"]
    require(integer(observed) and integer(end))
    require(observed <= received < end <= observed + 60)
    return check_offer(
        {
            "merchant": MERCHANT,
            "sku": sku,
            "currency": currency,
            "stock": True,
            "total": result["total"],
            "version": result["version"],
            "valid_until": end,
        }
    )


def publish(file, revision, price, *, stock=True):
    day = datetime.now(timezone.utc).date() + timedelta(days=1)
    data = {
        "@context": "https://schema.org",
        "@type": "Product",
        "sku": "Q",
        "name": "test product hidden from the client",
        "offers": {
            "@type": "Offer",
            "price": price,
            "priceCurrency": "USD",
            "availability": "https://schema.org/"
            + ("InStock" if stock else "OutOfStock"),
            "priceValidUntil": day.isoformat(),
        },
    }
    binary = prepare(
        json.dumps(data).encode(),
        version=revision,
        observed_at=iso(now()),
        scope="USD-US-all-in",
        through_zone="America/New_York",
        fixed_shipping="2.99",
    )
    temporary = file.with_suffix(".next")
    temporary.write_bytes(binary)
    temporary.replace(file)


async def exercise(folder):
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters

    file, db = folder / "catalog.json", folder / "private.sqlite"
    node = shutil.which("node")
    require(node is not None)
    params = StdioServerParameters(
        command=node, args=[str(SERVER), "--catalog", str(file)]
    )
    calls = []
    versions = []

    async def discover(client):
        listing = await client.list_tools()
        require([tool.name for tool in listing.tools] == ["offerwatch_get"])
        versions.append(client.protocol_version)

    async def read(client):
        reply = await client.call_tool(
            "offerwatch_get", {"sku": "Q", "currency": "USD"}, read_timeout_seconds=5
        )
        require(not reply.is_error and len(reply.content) == 1)
        q = reply.structured_content
        require(json.loads(reply.content[0].text) == q)
        offer = project(q, "Q", "USD", now())
        calls.append((q["version"], q["status"], q["total"]))
        return offer

    publish(file, 1, "49.99")
    agent = Agent(db, now)
    async with Client(params) as client:
        await discover(client)
        base = await read(client)
        require(base["total"] == 5298)
        end = now() + 300

        def grant():
            return agent.propose(
                base,
                "local-only",
                approved=True,
                ceiling=4298,
                kind="price",
                expires=end,
            )

        watch, stopped, no_recheck = grant(), grant(), grant()
        active = await read(client)
        for sub in (watch, stopped, no_recheck):
            require(
                agent.decide(sub, active, 1, "baseline", activate=True) == "duplicate"
            )

        publish(file, 2, "40.00")
        one_over = await read(client)
        require(one_over["total"] == 4299)
        require(agent.decide(watch, one_over, 2, "over") == "ineligible")
        publish(file, 3, "38.00", stock=False)
        require(await read(client) is None and calls[-1][1] == "sold_out")
        agent.note_change(watch, calls[-1][0])
        publish(file, 4, "38.00")
        candidate = await read(client)
        require(candidate["total"] == 4099)
        agent.revoke(stopped)
        require(agent.decide(stopped, candidate, 4, "stopped") == "inactive")
        # A file change by itself does not notify a client. The control
        # takes no new read and commits a now-withdrawn, unexpired amount.
        publish(file, 5, "49.99")
        require(agent.decide(no_recheck, candidate, 4, "control") == "recorded")
        correction = await read(client)
        require(correction["total"] == 5298 and correction["version"] == 5)
        agent.note_change(watch, correction["version"])
        require([r["sub"] for r in agent.receipts()] == [no_recheck])

    # Reopen the decision store and start a new MCP process. The transport
    # has no memory of the version floor. The private database still has it.
    agent = Agent(db, now)
    async with Client(params) as client:
        await discover(client)
        require(agent.decide(watch, candidate, 4, "old") == "behind")
        current = await read(client)
        require(current["total"] == 5298)
        require(agent.decide(watch, current, 5, "correction") == "ineligible")
        publish(file, 6, "39.99")
        last = await read(client)
        require(last["total"] == 4298)
        require(agent.decide(watch, last, 6, "final") == "recorded")
        require(agent.decide(watch, last, 6, "repeat") == "inactive")

    all_receipts = Agent(db, now).receipts()
    receipts = [r for r in all_receipts if r["sub"] != no_recheck]
    control = [r for r in all_receipts if r["sub"] == no_recheck]
    require(
        len(control) == 1 and control[0]["version"] == 4 and control[0]["total"] == 4099
    )
    require(len(receipts) == 1 and receipts[0]["sub"] == watch)
    require((receipts[0]["total"], receipts[0]["version"]) == (4298, 6))
    return {
        "synthetic": True,
        "python_mcp": version("mcp"),
        "protocols": versions,
        "calls": calls,
        "local_receipts": len(receipts),
        "receipt_cents": receipts[0]["total"],
        "receipt_revision": receipts[0]["version"],
        "revoked_receipts": sum(r["sub"] == stopped for r in receipts),
        "withdrawn_receipts": sum(r["version"] == 4 for r in receipts),
        "no_recheck_control": {
            "local_receipts": len(control),
            "withdrawn_receipts": sum(r["version"] == 4 for r in control),
            "receipt_cents": control[0]["total"],
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        report = asyncio.run(exercise(Path(temp)))
    raw = (json.dumps(report, indent=2, sort_keys=True) + "\n").encode()
    if args.save:
        REPORT.write_bytes(raw)
    elif REPORT.read_bytes() != raw:
        raise SystemExit("Catalog bridge result changed")
    print(report)

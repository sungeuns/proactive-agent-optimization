"""Exercise a seller's timing hint and separately approved local MCP reads."""

import argparse
import asyncio
import json
import random
import shutil
import subprocess
import tempfile
from importlib.metadata import version
from pathlib import Path

from optional.catalog_bridge import ROOT, SERVER, now, project
from pao.core import Agent, iso, require
from pao.schedule import MARKETS, Schedule
from tools.prepare_catalog import prepare

REPORT = ROOT / "results/opening-bridge.json"
SKU, MARKET = "Q", "USD-US-all-in"
CURRENCY = MARKETS[MARKET]
SEED = 4361


def window(raw, observed):
    """Only public inputs reach the JavaScript extractor."""
    result = subprocess.run(
        [
            "node",
            "-e",
            """
const {extract} = require("./docs/window.js");
const [raw,sku,currency,observed] = JSON.parse(require("node:fs").readFileSync(0,"utf8"));
process.stdout.write(JSON.stringify(extract(raw,sku,currency,observed)));
""",
        ],
        input=json.dumps([raw, SKU, CURRENCY, observed]).encode(),
        cwd=ROOT,
        capture_output=True,
        check=True,
        timeout=5,
    )
    return json.loads(result.stdout)


def product(**offer):
    return json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "Product",
            "sku": SKU,
            "offers": {"@type": "Offer", "priceCurrency": CURRENCY, **offer},
        }
    )


def publish(file, revision, observed, price):
    raw = product(
        price=price,
        availability="https://schema.org/InStock",
        validThrough=iso(observed + 120),
    )
    data = prepare(
        raw.encode(),
        version=revision,
        observed_at=iso(observed),
        scope=MARKET,
        fixed_shipping="2.99",
    )
    temporary = file.with_suffix(".new")
    temporary.write_bytes(data)
    temporary.replace(file)


def decide(agent, ticket, result):
    """The catalog's 60-second TTL alone cannot establish a post-opening observation."""
    received = agent.clock()
    quote = project(result, ticket.sku, MARKETS[ticket.market], received)
    if quote is None:
        return "withheld"
    if not ticket.due <= received < ticket.deadline:
        return "outside"
    if result["observed_at"] < ticket.due:
        return "predates_due"
    # Keep both the timer end and the quote expiry in force through inbox commit.
    quote["valid_until"] = min(quote["valid_until"], ticket.deadline)
    return agent.decide(ticket.sid, quote, ticket.minimum, "local:schedule")


async def exercise(folder):
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters

    node = shutil.which("node")
    require(node is not None)
    file, db = folder / "public.json", folder / "private.sqlite"
    params = StdioServerParameters(
        command=node, args=[str(SERVER), "--catalog", str(file)]
    )
    protocols, calls = [], []

    async def discover(client):
        listing = await client.list_tools()
        require([tool.name for tool in listing.tools] == ["offerwatch_get"])
        protocols.append(client.protocol_version)

    async def read(client):
        reply = await client.call_tool(
            "offerwatch_get", {"sku": SKU, "currency": CURRENCY}, read_timeout_seconds=5
        )
        require(not reply.is_error and len(reply.content) == 1)
        public = reply.structured_content
        require(json.loads(reply.content[0].text) == public)
        calls.append(public["version"])
        return public

    # The private clock advances by event. The Node server uses actual UTC.
    # Anchor the synthetic run just in the past so the server checks real freshness.
    origin = now() - 15
    current = origin
    opening, closing = origin + 5, origin + 50
    public_window = product(validFrom=iso(opening), validThrough=iso(closing))
    interval = window(public_window, origin)
    require(interval == {"start": opening, "end": closing})
    publish(file, 1, origin, "49.99")
    agent = Agent(db, lambda: current)
    calendar = Schedule(agent)
    watches = {}
    offsets = {
        "pre_opening": 0,
        "over_limit": 1,
        "at_limit": 2,
        "cancelled": 0,
        "revoked": 0,
        "no_permission": 0,
    }
    order = list(offsets)
    random.Random(SEED).shuffle(order)
    async with Client(params) as client:
        await discover(client)
        base = project(await read(client), SKU, CURRENCY, current)
        require(base["total"] == 5298)
        for label in order:
            watches[label] = agent.propose(
                base,
                "local-only",
                approved=True,
                ceiling=4298,
                kind="price",
                expires=origin + 90,
            )
        active = project(await read(client), SKU, CURRENCY, current)
        for label, sid in watches.items():
            require(agent.decide(sid, active, 1, "setup", activate=True) == "duplicate")
            if label != "no_permission":
                calendar.approve(
                    sid, approved=True, market=MARKET, offset=offsets[label]
                )
            status = calendar.suggest(
                sid, sku=SKU, market=MARKET, revision=11, **interval
            )
            require(status == ("ignored" if label == "no_permission" else "scheduled"))
        require(
            calendar.suggest(
                watches["cancelled"],
                sku=SKU,
                market=MARKET,
                revision=12,
                start=None,
                end=None,
            )
            == "cancelled"
        )
        agent.revoke(watches["revoked"])
        require(calendar.next_due() == opening and calendar.claim() is None)
        current = opening - 1
        publish(file, 2, current, "39.99")
    setup_reads = len(calls)

    agent = Agent(db, lambda: current)
    calendar = Schedule(agent)
    outcomes = {}
    async with Client(params) as client:
        await discover(client)
        for label, revision, price, expected in (
            ("pre_opening", 2, None, "predates_due"),
            ("over_limit", 3, "40.00", "ineligible"),
            ("at_limit", 4, "39.99", "recorded"),
        ):
            current = calendar.next_due()
            require(current == opening + offsets[label])
            if price is not None:
                publish(file, revision, current, price)
            ticket = calendar.claim()
            require(ticket is not None and ticket.sid == watches[label])
            require((ticket.sku, ticket.market, ticket.due) == (SKU, MARKET, current))
            public = await read(client)
            require(public["version"] == revision and public["status"] == "ready")
            outcome = decide(agent, ticket, public)
            require(outcome == expected)
            outcomes[label] = {
                "seconds_after_open": ticket.due - opening,
                "observation_minus_due": public["observed_at"] - ticket.due,
                "total_cents": public["total"],
                "decision": outcome,
            }
        require(calendar.next_due() is None and calendar.claim() is None)
    restored = Agent(db, lambda: current)
    require(Schedule(restored).claim() is None)
    receipts = restored.receipts()
    require(calls == [1, 1, 2, 3, 4])
    require(len(receipts) == 1 and receipts[0]["sub"] == watches["at_limit"])
    require((receipts[0]["total"], receipts[0]["version"]) == (4298, 4))
    return {
        "synthetic": True,
        "order_seed": SEED,
        "python_mcp": version("mcp"),
        "protocols": protocols,
        "read_revisions": calls,
        "setup_reads": setup_reads,
        "scheduled_reads": len(calls) - setup_reads,
        "without_reads": sorted(set(watches) - set(outcomes)),
        "claims": outcomes,
        "provisional_local_receipts": len(receipts),
        "receipt_cents": receipts[0]["total"],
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
        raise SystemExit("Scheduled bridge result changed")
    print(raw.decode(), end="")

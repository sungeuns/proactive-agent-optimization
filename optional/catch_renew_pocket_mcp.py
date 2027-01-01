"""Exercise two installed MCP SDKs over local pipes and synthetic throwaway data."""

import argparse
import asyncio
import json
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import offerwatch_renew_pocket as pocket
from tools.offerwatch_renew_pocket_demo import sheet

ROOT = Path(__file__).resolve().parents[1]
NODE = """
const assert = require("node:assert/strict");
const path = require("node:path");
const local = require("node:module").createRequire(path.resolve("artifacts/mcp/package.json"));
const { Client } = local("@modelcontextprotocol/client");
const { StdioClientTransport } = local("@modelcontextprotocol/client/stdio");
const [protocol, command, ...args] = process.argv.slice(1);
const channel = new StdioClientTransport({command,args,env:{},stderr:"pipe"});
const mode = protocol === "2025-11-25" ? "legacy" : {pin:protocol};
const client = new Client({name:"pocket-check",version:"1.0"},{versionNegotiation:{mode}});
async function test() {
  const opts = {timeout:4000};
  try {
    await client.connect(channel,opts);
    assert.equal(client.getNegotiatedProtocolVersion(),protocol);
    const tools = (await client.listTools({},opts)).tools;
    assert.deepEqual(tools.map(x=>x.name),["offerwatch_inbox"]);
    for (let i=0;i<2;i++) {
      const x = await client.callTool({name:"offerwatch_inbox",arguments:{}},undefined,opts);
      assert.equal(x.isError,false);
      assert.deepEqual(JSON.parse(x.content[0].text), x.structuredContent);
      console.log(JSON.stringify(x.structuredContent));
    }
  } finally { await client.close(); }
}
test().catch(e=>{console.error(e);process.exitCode=1});
"""


def seed(path):
    scope = ["shop-kr", "WX-101", "63122"]
    base = pocket.now() - 5000
    pocket.start(path, sheet(scope, base, [1]), 100000, True)
    gap = pocket.sync(path, sheet(scope, base, [1, 3, 4]))
    pocket.need(gap["status"] == "incomplete")
    ask = pocket.sync(path, sheet(scope, base, [2, 4]))
    ready = pocket.confirm(
        path,
        {
            "scope": scope,
            "revision": 4,
            "checked": pocket.now(),
            "ticket": ask["ticket"],
            "unit": 95000,
            "fee": 4000,
            "available": True,
            "until": base + 45000,
        },
    )
    pocket.need(ready["status"] == "ready" and ready["total"] == 99000)
    return ready


async def python_probe(python, args, protocol, path, expected):
    from mcp.client import Client
    from mcp.client.stdio import StdioServerParameters

    mode = "legacy" if protocol == "2025-11-25" else "auto"
    transport = StdioServerParameters(command=python, args=args, env={})
    async with Client(transport, mode=mode, read_timeout_seconds=4) as client:
        pocket.need(client.protocol_version == protocol)
        tools = (await client.list_tools()).tools
        pocket.need([t.name for t in tools] == ["offerwatch_inbox"])
        for turn in range(2):
            before = path.read_bytes()
            for _ in range(2):
                result = await client.call_tool("offerwatch_inbox", {})
                pocket.need(
                    result.is_error is False
                    and result.structured_content == expected
                    and json.loads(result.content[0].text) == expected
                )
            pocket.need(before == path.read_bytes())
            if not turn:
                pocket.revoke(path)
                expected = {"status": "empty"}


def probe(python, entry, protocol):
    with TemporaryDirectory() as tmp:
        path = Path(tmp).resolve() / "private.db"
        args = ["-B", "-I", "-S", *entry, str(path)]
        asyncio.run(python_probe(python, args, protocol, path, seed(path)))
        path = path.with_name("second.db")
        expected = seed(path)
        args[-1] = str(path)
        for turn in range(2):
            before = path.read_bytes()
            run = subprocess.run(
                ["node", "-e", NODE, protocol, python, *args],
                capture_output=True,
                check=True,
                text=True,
                timeout=12,
                cwd=ROOT,
            )
            pocket.need(
                [json.loads(x) for x in run.stdout.splitlines()] == [expected, expected]
            )
            pocket.need(before == path.read_bytes())
            if not turn:
                pocket.revoke(path)
                expected = {"status": "empty"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--pyz", type=Path)
    options = parser.parse_args()
    entry = [str(ROOT / "tools/offerwatch_renew_pocket_mcp.py")]
    if options.pyz:
        entry = [str(options.pyz.resolve(strict=True)), "mcp"]
    package = (
        ROOT / "artifacts/mcp/node_modules/@modelcontextprotocol/client/package.json"
    )
    print("SDKs", version("mcp"), json.loads(package.read_text())["version"])
    for protocol in ("2025-11-25", "2026-07-28"):
        probe(options.python, entry, protocol)
        print(protocol, "Python & Node ready x2 / revoked empty x2 OK")


if __name__ == "__main__":
    main()

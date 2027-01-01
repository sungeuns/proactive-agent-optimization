"""Verify a recorded, offline OpenClaw resource read. --replay needs Bubblewrap."""

import argparse
import inspect
import json
import subprocess
import tempfile
from pathlib import Path

from tools.sale_times import unique

from . import catch_finish_host as old
from . import catch_renew_reconnect_kit as kit
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-renew-openclaw-plan.ko.md"
FILE = ROOT / "results/measured/catch-renew-openclaw.json"
PLAN_SHA = "40b2237923fdff94aee58e4be65641d448161c415bf7911945c63b5d9551fd5f"
ZIP_SHA = "59f556da4c0033c67d4af6f716fce3b36e832d6a357c6d23c85ad1f994b6f424"
PIN = "2769012568c183a0356913763a2735dcc931b9d9b390f335992cbd2b644c0ea8"

# A new Node process and session runtime for each read. The Python observer only
# records the failed server's exit status. Healthy reads use the unwrapped ZIP.
HOST = r"""
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const root = "/lab/openclaw";
const stage = process.argv[2];
const uri = "offerwatch://local/regular-prices";
const flags = ["-I", "-B", "-S"];
const args = [
  ...flags,
  "/lab/reconnect.zip",
  "mcp",
  "Demo",
  "/tmp/public.csv",
  "/tmp/seller/state",
];
const observer = `
import subprocess,sys
p=subprocess.run([sys.executable,*sys.argv[1:]],stderr=subprocess.PIPE,timeout=10)
if p.returncode==2 and p.stderr==b"hold\\n":
    with open("/tmp/held","w") as f:
        f.write("hold")
sys.exit(p.returncode)
`;
async function run() {
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  const cfg = {
    mcp: {
      servers: {
        shop: {
          command: "/usr/bin/python3",
          enabled: true,
          args: stage === "edited" ? [...flags, "-c", observer, ...args] : args,
        },
      },
    },
  };
  fs.writeFileSync("/tmp/config.json", JSON.stringify(cfg));
  const { createSessionMcpRuntime } = await import(
    root + "/dist/agents/agent-bundle-mcp-runtime.js"
  );
  const runtime = await createSessionMcpRuntime({
    sessionId: "test-" + stage,
    cfg,
    workspaceDir: "/tmp/workspace",
    manifestRegistry: { plugins: [] },
  });
  try {
    if (stage === "edited") {
      await assert.rejects(async () => {
        await runtime.getCatalog();
        await runtime.readResource("shop", uri);
      });
      assert.equal(fs.readFileSync("/tmp/held", "utf8"), "hold");
      return { status: "hold" };
    }
    const catalog = await runtime.getCatalog();
    assert.deepEqual(Object.keys(catalog.servers), ["shop"]);
    assert.equal(catalog.servers.shop.title, "offerwatch-price-history");
    assert.deepEqual(catalog.tools, []);
    const resources = await runtime.listResources("shop", {});
    assert.deepEqual(
      resources.map((r) => r.uri),
      [uri],
    );
    const result = await runtime.readResource("shop", uri);
    const text = result.contents[0].text;
    assert.deepEqual(result, {
      contents: [{ uri, mimeType: "application/json", text }],
    });
    return { tools: catalog.tools.length, resources: resources.length, text };
  } finally {
    await runtime.dispose();
    await runtime.joinCleanup?.();
  }
}
run()
  .then((out) => {
    // A failed server can send host diagnostics to standard output.
    fs.writeFileSync("/tmp/" + stage + ".json", JSON.stringify(out), {
      flag: "wx",
    });
    process.exit(0);
  })
  .catch((error) => {
    console.error(error);
    process.exit(1);
  });
"""


def isolated():
    """Only the isolated interpreter receives this function, never the repository."""
    import hashlib
    import json
    import os
    import platform
    import subprocess
    import sys
    import zipfile
    from pathlib import Path

    os.umask(0o077)
    root = Path("/lab/openclaw")
    app = Path("/lab/reconnect.zip")
    assert os.environ["HOME"] == "/tmp/home" and Path.cwd() == Path("/tmp/workspace")
    assert all(
        not Path(p).exists() for p in ("/home", "/tmp/config.json", "/tmp/state")
    )
    assert all(
        not os.access(p, os.W_OK)
        for p in (app, root, __file__, "/lab/node", "/lab/worker.cjs", Path.cwd())
    )
    interfaces = [
        r.split(":")[0].strip()
        for r in Path("/proc/net/dev").read_text().splitlines()[2:]
    ]
    assert interfaces == ["lo"]
    sys.path.insert(0, str(app))
    from tools.offerwatch_renew_calendar import pack
    from tools.offerwatch_renew_lookup import from_packet

    def version(folder):
        return json.loads((folder / "package.json").read_bytes())["version"]

    result = {
        "openclaw": version(root),
        "sdk": version(root / "node_modules/@modelcontextprotocol/client"),
        "runtime": hashlib.sha256(
            (root / "dist/agents/agent-bundle-mcp-runtime.js").read_bytes()
        ).hexdigest(),
        "node": subprocess.check_output(["/lab/node", "--version"], text=True).strip(),
        "python": platform.python_version(),
        "bundle": hashlib.sha256(app.read_bytes()).hexdigest(),
        "interfaces": interfaces,
        "temporary_config": True,
        "readonly_inputs": True,
        "live_gateway": False,
        "model_calls": 0,
        "sessions": {},
    }
    private = Path("/tmp/seller")
    private.mkdir(mode=0o700)
    csv = Path("/tmp/public.csv")
    with zipfile.ZipFile(app) as archive:
        full = archive.read("examples/renew-calendar/shift.csv")
    lines = full.splitlines(keepends=True)
    early, mid = b"".join(lines[:17]), b"".join(lines[:25])
    normal = b"BAG,1767830400000,1767830400100,120000,120000"
    assert mid.count(normal) == 1
    edited = mid.replace(normal, normal[:-6] + b"110000")
    assert len(edited) == len(mid) and pack(edited) != pack(mid)

    def select(body, since=1767225600100):
        return from_packet(body, since=since, watched=["BAG", "BOX"], slots=2)["check"]

    for stage, raw in (
        ("first", early),
        ("resume", mid),
        ("edited", edited),
        ("restored", full),
    ):
        temp = csv.with_suffix(".new")
        temp.write_bytes(raw)
        temp.replace(csv)
        if stage == "first":
            subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-S",
                    app,
                    "init",
                    "Demo",
                    csv,
                    private / "state",
                ],
                check=True,
                timeout=6,
            )
        subprocess.run(
            ["/lab/node", "/lab/worker.cjs", stage],
            stdout=subprocess.DEVNULL,
            timeout=30,
            check=True,
        )
        record = json.loads(Path(f"/tmp/{stage}.json").read_bytes())
        if stage != "edited":
            body = record.pop("text").encode("ascii")
            assert body == pack(raw)
            record.update(end=json.loads(body)[1], check=select(body), bytes=len(body))
            if stage == "restored":
                record["after_resume"] = select(
                    body, result["sessions"]["resume"]["end"]
                )
        result["sessions"][stage] = record
    result["if_edited"] = select(pack(edited + full[len(mid) :]))
    print(json.dumps(result))


def command(directory, app):
    worker, driver = directory / "worker.cjs", directory / "trial.py"
    worker.write_text(HOST)
    driver.write_text(inspect.getsource(isolated) + "\nisolated()\n")
    cmd = old.sandbox(app)
    need(cmd[-3:] == ["--", "/lab/node", "/lab/worker.cjs"])
    cmd[cmd.index(old.WORKER)] = worker
    cmd[cmd.index("/lab/finish.pyz")] = "/lab/reconnect.zip"
    return [
        *cmd[:-3],
        "--ro-bind",
        driver,
        "/lab/trial.py",
        "--",
        "/usr/bin/python3",
        "-I",
        "-B",
        "-S",
        "/lab/trial.py",
    ]


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    script = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(script.count(marker) == 1)
    return {
        "plan": PLAN_SHA,
        "script": digest(script.replace(marker, b'PIN = ""')),
        "sandbox": digest(Path(old.__file__).read_bytes()),
    }


def expected():
    def success(end, checks, size):
        return {"resources": 1, "tools": 0, "end": end, "check": checks, "bytes": size}

    return {
        "openclaw": "2026.12.12",
        "sdk": "2.4.0",
        "python": "3.14.4",
        "node": "v24.19.0",
        "runtime": "0d2bff2ec0e414d52df18854afed746f90259bf6b53c48292b773d2711cba41a",
        "interfaces": ["lo"],
        "temporary_config": True,
        "readonly_inputs": True,
        "live_gateway": False,
        "model_calls": 0,
        "bundle": ZIP_SHA,
        "sessions": {
            "first": success(1767657600100, [], 185),
            "resume": success(1767916800100, ["BAG"], 184),
            "edited": {"status": "hold"},
            "restored": success(1768089600100, ["BAG", "BOX"], 254)
            | {"after_resume": ["BOX"]},
        },
        "if_edited": ["BOX"],
    }


def check(doc):
    exact(doc, {"sources": sources(), "checks": expected()})
    return doc


def measure():
    signature = sources()
    bundle = kit.OUT.read_bytes()
    need(digest(bundle) == ZIP_SHA and bundle == kit.package())
    with tempfile.TemporaryDirectory() as home:
        directory = Path(home).resolve()
        app = directory / "reconnect.zip"
        app.write_bytes(bundle)
        result = subprocess.check_output(
            command(directory, app), env={}, stdin=subprocess.DEVNULL, timeout=135
        )
    return check(
        {"sources": signature, "checks": json.loads(result, object_pairs_hook=unique)}
    )


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        data = canonical(measure())
        with FILE.open("xb") as output:
            output.write(data)
        print(digest(data))
    else:
        record = read()
        if args.replay:
            exact(record, measure())
        print(json.dumps(record["checks"], sort_keys=True))

"""Run the installed OpenClaw native MCP reader without a live profile, network or model."""

import inspect
import json
import subprocess
import tempfile
from hashlib import sha256
from pathlib import Path

from . import catch_finish_host as host

ROOT = host.ROOT
WORKER = Path(__file__).with_name("catch_renew_firstreturn_host.cjs")
PLAN = ROOT / "research/catch-renew-firstreturn-host-plan.ko.md"
CLI = ROOT / "tools/offerwatch_renew_firstreturn.py"
SERVER = ROOT / "tools/offerwatch_renew_firstreturn_mcp.py"
OUT = ROOT / "results/measured/catch-renew-firstreturn-host.json"
LAB = ROOT / "artifacts/ow-firstreturn"


def sources():
    return {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (
            WORKER,
            PLAN,
            CLI,
            SERVER,
            Path(__file__).resolve(),
            Path(host.__file__).resolve(),
            ROOT / "optional/skill_openclaw.py",
        )
    }


def isolated():
    import hashlib
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path

    os.umask(0o077)
    root = Path("/lab/openclaw")
    assert Path.cwd() == Path("/tmp/workspace")
    assert os.environ["HOME"] == "/tmp/home" and not Path("/home").exists()
    assert not Path("/tmp/config.json").exists() and not Path("/tmp/state").exists()
    assert not any(
        os.access(Path(p), os.W_OK)
        for p in (
            root,
            "/lab/ReturnMCP.py",
            "/lab/Return.py",
            "/lab/worker.cjs",
            Path.cwd(),
        )
    )
    assert [
        s.split(":")[0].strip()
        for s in Path("/proc/net/dev").read_text().splitlines()[2:]
    ] == ["lo"]
    sys.path.insert(0, "/lab")
    import Return as app

    def version(where):
        return json.loads((where / "package.json").read_bytes())["version"]

    result = {
        "openclaw": version(root),
        "client": version(root / "node_modules/@modelcontextprotocol/client"),
        "runtime": hashlib.sha256(
            (root / "dist/agents/agent-bundle-mcp-runtime.js").read_bytes()
        ).hexdigest(),
        "network": ["lo"],
        "profile": "temporary",
        "model_calls": 0,
        "sessions": [],
    }
    where = Path("/tmp/buyer.db")
    app.setup(where, "demo", "OW-D", 1, 105000, 110000)
    for stage, start, prices in [
        ("same", 1, [105000, 104000, 105000]),
        ("again", 2, [104000, 105000, 120000, 105000]),
        ("repeat", 2, [104000, 105000, 120000, 105000]),
        ("broken", 0, []),
        ("gap", 7, [105000]),
        ("high", 6, [120000]),
        ("off", 6, [120000, 105000]),
    ]:
        if stage == "off":
            app.stop(where)
        content = (
            app.encode(app.publish("demo", "OW-D", start, prices))
            if prices
            else '{"store":'
        )
        tmp = Path("/tmp/staging")
        tmp.write_text(content)
        tmp.replace("/tmp/public.json")
        subprocess.run(
            ["/lab/node", "/lab/worker.cjs", stage],
            stdout=subprocess.DEVNULL,
            timeout=35,
            check=True,
        )
        row = json.loads(Path(f"/tmp/{stage}.json").read_bytes())
        packet = app.read_json(row["text"])
        if stage == "broken":
            assert packet == {"status": "hold"}
            state = packet
        else:
            assert content == row["text"]
            state = app.settle(where, packet)
            if state == {"status": "check"}:
                state = app.settle(
                    where,
                    packet,
                    {
                        "store": "demo",
                        "sku": "OW-D",
                        "currency": "KRW",
                        "units": 1,
                        "amount": 110000,
                        "last": 5,
                        "validUntil": 1000,
                        "status": 201,
                    },
                    750,
                )
        result["sessions"].append(
            row | {"stage": stage, "local": state, "position": app.state(where)[2]}
        )
    print(json.dumps(result))


def capture():
    LAB.mkdir(exist_ok=True, parents=True)
    sig = sources()
    with tempfile.TemporaryDirectory(dir=LAB) as td:
        driver = Path(td) / "trial.py"
        driver.write_text(inspect.getsource(isolated) + "\nisolated()\n")
        cmd = host.sandbox(CLI)
        if cmd[-3:] != ["--", "/lab/node", "/lab/worker.cjs"]:
            raise ValueError("host drift")
        cmd[cmd.index(host.WORKER)] = WORKER
        cmd[cmd.index("/lab/finish.pyz")] = "/lab/Return.py"
        cmd = [
            *cmd[:-3],
            "--ro-bind",
            SERVER,
            "/lab/ReturnMCP.py",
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
        data = json.loads(subprocess.check_output(cmd, timeout=285))
    if sig != sources():
        raise ValueError("source drift")
    return {"sources": sig, "observed": data}


if __name__ == "__main__":
    raw = (json.dumps(capture(), indent=2) + "\n").encode()
    path = LAB / (sha256(raw).hexdigest() + ".json")
    path.write_bytes(raw)
    print(path.relative_to(ROOT))

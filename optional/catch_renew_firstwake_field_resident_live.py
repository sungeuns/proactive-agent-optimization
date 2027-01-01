"""Use the same OpenClaw timer worker with one local Python child for all callbacks."""

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if __package__:
    from . import catch_renew_firstwake_field_burst as burst
    from . import catch_renew_firstwake_field_group as group
    from . import catch_renew_firstwake_field_live as lab
else:
    import Burst as burst
    import Group as group


def worker():
    old = lab.WORKER.read_text()
    start = "  await service.start();"
    call = 'const row = adapter("callback", job.id, String(fired));'
    stop = "  service.stop();"
    for marker in (start, call, stop):
        lab.need(old.count(marker) == 1)
    # A shared child reads lines sequentially. The scheduler may submit
    # more than one request without blocking the Node event loop.
    pipe = r"""
  const child = require("node:child_process").spawn(
    "/usr/bin/python3", ["-B","-S","/lab/run.py","resident"], {stdio:["pipe","pipe","inherit"]});
  const line = require("node:readline").createInterface({input:child.stdout, terminal:false});
  const replies = new Map();
  const ready = new Promise(resolve => replies.set("ready",resolve));
  line.on("line", s => {
    const [id,value] = JSON.parse(s);
    assert(replies.has(id));
    replies.get(id)(value);
    replies.delete(id);
  });
  function query(id,fired) {
    return new Promise(resolve=>{
      assert(!replies.has(id));
      replies.set(id,resolve);
      child.stdin.write(JSON.stringify([id,fired])+"\n");
    });
  }
  const exited=new Promise(resolve=>child.once("exit",resolve));
  result.child = await ready;
  await service.start();"""
    return (
        old.replace(start, pipe)
        .replace(call, "const row = await query(job.id, fired);")
        .replace(
            stop,
            "  child.stdin.end(); assert.equal(await exited,0); assert.equal(replies.size,0);\n"
            + stop,
        )
    )


def compare():
    docs = burst.fixture(1900000000, 0)
    ms = 1900000011000
    data = [
        d
        | {
            "fired_ms": ms,
            "quote": burst.quote(d["watch"]["sku"], ms),
            "now_ms": ms + 1,
        }
        for d in docs
    ]
    versions = {
        "single": lambda: [burst.wake.decide("review", d) for d in data],
        "group": lambda: group.decide("review", data),
    }
    out = {k: [] for k in versions}
    reference = versions["single"]()
    for i in range(31):
        for name in ["single", "group"] if i % 2 == 0 else ["group", "single"]:
            start = time.perf_counter_ns()
            decisions = versions[name]()
            elapsed = time.perf_counter_ns() - start
            burst.need(decisions == reference)
            if i:
                out[name].append(elapsed)
    return {"actions": [r["action"] for r in reference], "ns": out}


def sources():
    paths = [
        Path(__file__),
        Path(group.__file__),
        lab.ROOT / "research/catch-renew-firstwake-field-resident-plan.ko.md",
    ]
    return (
        burst.sources()
        | {
            str(p.resolve().relative_to(lab.ROOT)): lab.sha(p.read_bytes())
            for p in paths
        }
        | {"worker": lab.sha(worker().encode())}
    )


def measure():
    pin = sources()
    lab.WORK.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=lab.WORK) as temp:
        script = Path(temp) / "resident.cjs"
        script.write_text(worker())
        cmd = lab.sandbox()
        cmd[cmd.index(Path(lab.__file__))] = Path(__file__)
        cmd[cmd.index(lab.WORKER)] = script
        where = cmd.index("--remount-ro")
        cmd[where:where] = [
            "--ro-bind",
            Path(burst.__file__),
            "/lab/Burst.py",
            "--ro-bind",
            Path(group.__file__),
            "/lab/Group.py",
        ]
        trial = subprocess.check_output(
            cmd, env={}, stdin=subprocess.DEVNULL, timeout=95
        )
    lab.need(pin == sources())
    raw = (json.dumps({"sources": pin, **json.loads(trial)}, indent=2) + "\n").encode()
    path = lab.WORK / ("resident-" + lab.sha(raw) + ".json")
    with path.open("xb") as f:
        f.write(raw)
    print(path.relative_to(lab.ROOT))


if __name__ == "__main__":
    if __package__:
        measure()
    else:
        import os

        burst.need(Path(__file__) == Path("/lab/run.py"))
        command = sys.argv[1]
        if command == "supervise":
            trace = Path("/tmp/resident.json")
            with trace.open("xb") as f:
                subprocess.run(
                    ["/lab/node", "/lab/worker.cjs", "run"],
                    stdout=f,
                    stdin=subprocess.DEVNULL,
                    timeout=85,
                    check=True,
                )
            print(
                json.dumps(
                    {
                        "run": json.loads(trace.read_bytes()),
                        "base": int((burst.LOCAL / "base").read_text()),
                        "compare": compare(),
                    }
                )
            )
        elif command == "batch":
            print(json.dumps(burst.book()))
        else:
            burst.need(command == "resident")
            print(json.dumps(["ready", os.getpid()]), flush=True)
            for line in sys.stdin:
                key, fired = json.loads(line)
                print(
                    json.dumps(
                        [key, burst.callback(key, fired) | {"child": os.getpid()}]
                    ),
                    flush=True,
                )

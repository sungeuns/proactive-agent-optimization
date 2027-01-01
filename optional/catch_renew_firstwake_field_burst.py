"""Local follow-up. Reuse the exact timer worker with a grouped private callback."""

import json
import subprocess
import sys
import time
from pathlib import Path

if __package__:
    from . import catch_renew_firstwake_field_live as lab
    from . import catch_renew_firstwake_field_wake as wake
else:
    import Wake as wake

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/catch-renew-firstwake-field-burst-plan.ko.md"
LOCAL = Path("/tmp/batch")
SIZES = (1, 8, 64, 64, 8, 1)
ITEMS = 64
need = wake.need


def millis():
    return time.time_ns() // 1_000_000


def fixture(base, index):
    at = base + 11 + index * 9
    row = {
        "from": base,
        "freeFrom": 100000,
        "delivery": 5000,
        "coupon": 3000,
        "through": at - 1,
    }
    closing = {
        "from": at + 1,
        "freeFrom": 100001,
        "delivery": 5000,
        "coupon": 0,
        "through": 0,
    }
    plan = {"store": "trial", "asof": base, "until": base + 90, "steps": [row, closing]}
    watch = {
        "store": "trial",
        "enabled": True,
        "until_ms": (base + 90) * 1000,
        "price": 100000,
        "prior": 102000,
        "limit": 100000,
        "coupon": True,
    }
    return [
        {
            "kind": "json",
            "calendar": wake.app.render(plan, "json"),
            "watch": watch | {"sku": f"item-{i:02}"},
        }
        for i in range(ITEMS)
    ]


def chunks(group, width):
    return [group[k : k + width] for k in range(0, len(group), width)]


def book():
    LOCAL.mkdir()
    base = millis() // 1000
    (LOCAL / "base").write_text(str(base))
    jobs = {}
    for i, width in enumerate(SIZES):
        # The local map retains item details. Send only the group id and
        # its common wake time to the isolated scheduler.
        for group in chunks(fixture(base, i), width):
            ms = millis()
            decisions = [wake.decide("next", d | {"now_ms": ms}) for d in group]
            need(
                all(d == decisions[0] and d["action"] == "schedule" for d in decisions)
            )
            key = f"batch-{len(jobs):03}"
            (LOCAL / key).write_text(json.dumps(group))
            jobs[key] = {"result": decisions[0], "ms": ms}
    return jobs


def quote(sku, seen):
    offset = int(sku.split("-")[-1]) % 8
    return {
        "store": "trial",
        "sku": sku,
        "currency": "KRW",
        "quantity": 1,
        "stock": offset != 7,
        "total": 100000 + int(offset == 6),
        "observed_ms": seen,
        "expires_ms": seen + 1000,
    }


def callback(key, fired):
    need(key in [p.name for p in LOCAL.glob("batch-*")])
    group = json.loads((LOCAL / key).read_bytes())
    rows = []
    for d in group:
        now = millis()
        if wake.decide("next", d | {"now_ms": now})["action"] != "check":
            rows.append([now])
            continue
        q = quote(d["watch"]["sku"], millis())
        reviewed = millis()
        result = wake.decide(
            "review", d | {"fired_ms": fired, "quote": q, "now_ms": reviewed}
        )
        rows.append([now, q["observed_ms"], reviewed, result])
    return {"rows": rows}


def sources():
    paths = [PLAN, Path(__file__)]
    return lab.sources() | {
        str(p.resolve().relative_to(ROOT)): lab.sha(p.read_bytes()) for p in paths
    }


def measure():
    pin = sources()
    cmd = lab.sandbox()
    cmd[cmd.index(Path(lab.__file__))] = Path(__file__)
    trial = subprocess.check_output(cmd, env={}, stdin=subprocess.DEVNULL, timeout=95)
    need(pin == sources())
    raw = (
        json.dumps({"sources": pin, **json.loads(trial)}, ensure_ascii=False, indent=2)
        + "\n"
    ).encode()
    lab.WORK.mkdir(exist_ok=True, parents=True)
    path = lab.WORK / ("burst-" + lab.sha(raw) + ".json")
    with path.open("xb") as f:
        f.write(raw)
    print(path.relative_to(ROOT))


if __name__ == "__main__":
    if __package__:
        measure()
    else:
        need(Path(__file__) == Path("/lab/run.py"))
        command = sys.argv[1]
        if command == "supervise":
            # The worker makes one synchronous stdout write. A nonblocking
            # pipe may truncate a trace larger than its 64 KiB buffer.
            trace = Path("/tmp/burst.json")
            with trace.open("xb") as stream:
                subprocess.run(
                    ["/lab/node", "/lab/worker.cjs", "run"],
                    timeout=85,
                    stdin=subprocess.DEVNULL,
                    stdout=stream,
                    check=True,
                )
            raw = trace.read_bytes()
            print(
                json.dumps(
                    {"run": json.loads(raw), "base": int((LOCAL / "base").read_text())}
                )
            )
        elif command == "batch":
            print(json.dumps(book()))
        else:
            need(command == "callback")
            print(json.dumps(callback(sys.argv[2], int(sys.argv[3]))))

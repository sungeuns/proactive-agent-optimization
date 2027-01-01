"""Which local timer identities survive merchant corrections?"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

if __package__:
    from . import catch_renew_connect_field_live as base
else:
    import Field as base

ROOT = base.ROOT
agent, now, sha = base.agent, base.now, base.sha
LOCAL, save, read, stage = base.LOCAL, base.save, base.read, base.stage
PLAN = ROOT / "research/catch-renew-connect-field-reuse-plan.ko.md"
TREATMENTS = ("sku", "rank", "members", "time", "stale")
ITEMS = [f"R{i:02}" for i in range(48)]


def sources():
    paths = [Path(__file__), PLAN]
    return base.sources() | {
        str(p.relative_to(ROOT)): sha(p.read_bytes()) for p in paths
    }


def offset(key, second):
    i = int(key[1:])
    if not second:
        return 15 + i // 2
    if i < 2:
        return 39
    if i % 2:
        return 15 + i // 2
    return 16 + (i // 2) % 23


def tsv(base_time, second):
    text = ["id\tprice\tsale_price\tsale_price_effective_date\tavailability\tshipping"]
    for k in reversed(ITEMS) if second else ITEMS:
        start = base_time + offset(k, second)
        period = base.stamp(start, False) + "/" + base.stamp(start + 3, False)
        text.append(f"{k}\t102000 KRW\t97000 KRW\t{period}\tin_stock\tKR:::3000 KRW")
    return ("\n".join(text) + "\n").encode()


def permissions(base_time, second=False):
    return {
        k: {
            "prior": 105000,
            "limit": 100000,
            "enabled": True,
            "until": (base_time + 60) * 1000,
        }
        for k in ITEMS
    }


def identities(groups, mode):
    if mode == "sku":
        return {k: (t, [k]) for t, keys in groups for k in keys}
    if mode == "rank":
        return dict(enumerate(groups))
    if mode == "members":
        return {tuple(keys): (t, keys) for t, keys in groups}
    return {t: (t, keys) for t, keys in groups}


def plan(original, raw, watch, t):
    old, new = (agent.schedule(x, watch, t, wait=0) for x in (original, raw))
    jobs = {}
    for i, mode in enumerate(TREATMENTS):
        prior = identities(old, mode)
        current = identities(new, mode)
        for j, symbol in enumerate(prior | current):
            start, keys = current.get(symbol, (None, []))
            if mode == "stale" and start is not None and symbol in prior:
                keys = prior[symbol][1]
            jobs[f"w{i}{j:03}"] = [mode, start, keys]
    return jobs


def quote(base_time, key, t):
    start = (base_time + offset(key, True)) * 1000
    stop = start + 3000
    return {
        "id": key,
        "total": 100000 if start <= t < stop else 105000,
        "seen": t,
        "stock": True,
        "expires": min(t + 2000, stop) if start <= t < stop else t + 2000,
    }


def book():
    t = now()
    original = (LOCAL / "prior.tsv").read_bytes()
    raw = (LOCAL / "seller.tsv").read_bytes()
    watch = read("watches")
    jobs = plan(original, raw, watch, t)
    save("jobs", jobs)
    return {
        k: {
            "ms": t,
            "result": {"action": "schedule", "at_ms": start}
            if start
            else {"action": "cancel"},
        }
        for k, (_, start, keys) in jobs.items()
    }


def callback(job_id, fired, cache):
    if not cache:
        cache.update(
            table=agent.connect.feed((LOCAL / "seller.tsv").read_bytes()),
            jobs=read("jobs"),
            watches=read("watches"),
            base=read("clock"),
        )
    table = cache["table"]
    _mode, _start, keys = cache["jobs"][job_id]
    rows = []
    for key in keys:
        row = table.get(key)
        w = cache["watches"][key]
        before = now()
        if not agent.active(row, w, before):
            rows.append([key, before, "closed"])
            continue
        cart = quote(cache["base"], key, now())
        after = now()
        rows.append(
            [key, before, agent.review(key, row, w, cart, fired, after), cart, after]
        )
    return {"child": os.getpid(), "rows": rows}


def supervise():
    LOCAL.mkdir()
    base = now() // 1000
    save("clock", base)
    before = tsv(base, False)
    for name in ("seller.tsv", "prior.tsv"):
        (LOCAL / name).write_bytes(before)
    save("watches", permissions(base, False))
    initial = stage("book")
    issued = now()
    after = tsv(base, True)
    (LOCAL / "seller.tsv").write_bytes(after)
    save("watches", permissions(base, True))
    execute = stage("run")
    audit = stage("audit")
    return {
        "base": base,
        "feed": [sha(before), sha(after)],
        "book": initial,
        "issued": issued,
        "run": execute,
        "audit": audit,
    }


def measure():
    lab, resident = base.lab, base.resident
    pin = sources()
    with tempfile.TemporaryDirectory() as d:
        script = Path(d) / "agent.cjs"
        script.write_text(resident.worker())
        cmd = lab.sandbox()
        for old, new in ((Path(lab.__file__), Path(__file__)), (lab.WORKER, script)):
            cmd[cmd.index(old)] = new
        # Replace all unused Python application bindings. No workspace or owner settings.
        first = cmd.index(Path(lab.wake.__file__)) - 1
        last = cmd.index("--remount-ro")
        cmd[first:last] = [
            "--ro-bind",
            Path(base.__file__),
            "/lab/Field.py",
            "--ro-bind",
            Path(agent.__file__),
            "/lab/Schedule.py",
            "--ro-bind",
            Path(agent.connect.__file__),
            "/lab/offerwatch_renew_connect.py",
            "--ro-bind",
            Path(agent.connect.source.__file__),
            "/lab/lantern_latch_pulse_csv.py",
        ]
        raw = subprocess.check_output(cmd, stdin=subprocess.DEVNULL, env={}, timeout=85)
    agent.connect.need(pin == sources())
    return {"sources": pin, **json.loads(raw)}


if __name__ == "__main__":
    if __package__:
        print(json.dumps(measure(), indent=2))
    else:
        agent.connect.need(Path(__file__) == Path("/lab/run.py"))
        match sys.argv[1]:
            case "supervise":
                print(json.dumps(supervise()))
            case "batch":
                print(json.dumps(book()))
            case "resident":
                print(json.dumps(["ready", os.getpid()]), flush=True)
                cached = {}
                for line in sys.stdin:
                    key, fired = json.loads(line)
                    print(json.dumps([key, callback(key, fired, cached)]), flush=True)
            case _:
                raise ValueError("stage")

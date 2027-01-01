"""Local, opt-in field replay. Never talks to the owner's gateway, agents or customers."""

import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path

if __package__:
    from . import catch_renew_connect_field_schedule as agent
    from . import catch_renew_firstwake_field_live as lab
    from . import catch_renew_firstwake_field_resident_live as resident
else:
    import Schedule as agent

ROOT = Path(__file__).resolve().parents[1]
LOCAL = Path("/tmp/trial")
PLAN = ROOT / "research/catch-renew-connect-field-plan.ko.md"
FIRST = 29
# These are synthetic merchant fixtures, never inputs to the scheduler.
CHANGES = (
    (22, 22),
    (26, 14),
    (14, 26),
    (18, None),
    (19, 19),
    (None, 24),
    (21, 21),
    (18, 18),
    (25, 25),
    (17, 17),
)
BULK = [f"P{i:02}" for i in range(64)]
EDIT = [f"M{i:02}" for i in range(10)]
TREATMENTS = (
    "sku",
    "second",
    "bounded",
    "minimum",
    "grid1",
    "grid3",
    "refresh",
    "frozen",
)


def sha(raw):
    return sha256(raw).hexdigest()


def now():
    return time.time_ns() // 1000000


def sources():
    paths = [
        PLAN,
        Path(__file__),
        Path(agent.__file__),
        Path(agent.connect.__file__),
        Path(agent.connect.source.__file__),
        Path(lab.__file__),
        lab.WORKER,
        Path(resident.__file__),
    ]
    return {str(path.relative_to(ROOT)): sha(path.read_bytes()) for path in paths} | {
        "worker": sha(resident.worker().encode())
    }


def stamp(t, korean):
    tz = timezone(timedelta(hours=9)) if korean else timezone.utc
    return datetime.fromtimestamp(t, tz).isoformat().replace("+00:00", "Z")


def tsv(base, second):
    text = ["id\tprice\tsale_price\tsale_price_effective_date\tavailability\tshipping"]
    for k in BULK + EDIT:
        i = int(k[1:])
        bulk = k.startswith("P")
        offset = FIRST + i // 4 if bulk else CHANGES[i][int(second)]
        price = "97000 KRW" if offset is not None else ""
        if second and k == "M07":
            price = "97001 KRW"
        availability = "out_of_stock" if second and k == "M06" else "in_stock"
        period = ""
        if offset is not None:
            start = base + offset
            end = start + (17 if bulk else 3)
            period = stamp(start, i % 2) + "/" + stamp(end, i % 2)
        text.append(
            f"{k}\t102000 KRW\t{price}\t{period}\t{availability}\tKR:::3000 KRW"
        )
    return ("\n".join(text) + "\n").encode()


def permissions(base, second):
    return {
        k: {
            "prior": 105000,
            "limit": 100000,
            "enabled": not (second and k == "M04"),
            "until": (base + 61) * 1000,
        }
        for k in BULK + EDIT
    }


def grid(intervals, first):
    slots = range(first, first + 16000, 4000)
    chosen = {}
    for k, (left, right) in intervals.items():
        for t in slots:
            if left <= t <= right:
                chosen.setdefault(t, []).append(k)
                break
    return [(t, sorted(keys)) for t, keys in sorted(chosen.items())]


def plan(original, raw, watch, t):
    bulk = {k: watch[k] for k in BULK}
    edit = {k: watch[k] for k in EDIT}
    limits = agent.windows(raw, bulk, t, None)
    left = min(left for left, _ in limits.values())
    shared = {
        "sku": [(limits[k][0], [k]) for k in BULK],
        "second": agent.schedule(raw, bulk, t, wait=0),
        "bounded": agent.schedule(raw, bulk, t),
        "minimum": agent.combine(limits),
        "grid1": grid(limits, left + 1000),
        "grid3": grid(limits, left + 3000),
    }
    jobs = {}
    for group_id, name in enumerate(TREATMENTS):
        if name in shared:
            block = shared[name]
            for index, (start, keys) in enumerate(block):
                jobs[f"w{group_id}{index:03}"] = [name, start, keys]
        else:
            changed = agent.windows(
                raw if name == "refresh" else original, edit, t, wait=0
            )
            for index, k in enumerate(EDIT):
                start = changed[k][0] if k in changed else None
                jobs[f"w{group_id}{index:03}"] = [name, start, [k]]
    return jobs


def read(name):
    return json.loads((LOCAL / name).read_bytes())


def save(name, value):
    (LOCAL / name).write_text(json.dumps(value))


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


def quote(base, key, t):
    i = int(key[1:])
    if key.startswith("P"):
        start = (base + FIRST + i // 4) * 1000
        stop = start + (4000 if i % 4 == 2 else 17000)
        stock = not (i % 4 == 3 and i % 8 == 3) and t < stop
        over = i % 8 == 7
    else:
        slot = CHANGES[i][1]
        start = (base + (slot if slot else 80)) * 1000
        stop = start + 3000
        stock = key != "M06"
        over = key in ("M07", "M08")
    total = 100000 + int(over) if start <= t < stop else 105000
    return {
        "id": key,
        "total": total,
        "stock": stock,
        "seen": t,
        "expires": min(t + 2000, stop) if start <= t < stop else t + 2000,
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
        if key == "M09":
            w = w | {"enabled": False}
        after = now()
        rows.append(
            [key, before, agent.review(key, row, w, cart, fired, after), cart, after]
        )
    return {"child": os.getpid(), "rows": rows}


def stage(key):
    trace = LOCAL / key
    with trace.open("xb") as f:
        subprocess.run(
            ["/lab/node", "/lab/worker.cjs", key],
            stdout=f,
            stdin=subprocess.DEVNULL,
            timeout=65,
            check=True,
        )
    return read(key)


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

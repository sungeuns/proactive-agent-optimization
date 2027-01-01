"""Opt-in local lab. No network or account. Output only in artifacts/ow-firstwake-field."""

import json
import shutil
import subprocess
import sys
import time
from hashlib import sha256
from pathlib import Path

if __package__:
    from . import catch_renew_firstwake_field_wake as wake
else:
    import Wake as wake

app = wake.app
need = app.need
ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/catch-renew-firstwake-field-plan.ko.md"
WORKER = Path(__file__).with_suffix(".cjs")
WORK = ROOT / "artifacts/ow-firstwake-field"
LAB = Path("/tmp/trial")
# The publisher and the current cart simulator share a market clock. Neither
# scenario labels nor this table are passed to Wake.py or the scheduler.
SLOTS = {
    "steady": (16, 16),
    "earlier": (21, 14),
    "later": (14, 21),
    "cancel": (17, None),
    "revoke": (17, 17),
    "over": (18, 18),
    "stock": (19, 19),
    "late": (23, 23),
    "during": (20, 20),
}


def millis():
    return time.time_ns() // 1_000_000


def sha(raw):
    return sha256(raw).hexdigest()


def sources():
    paths = [
        PLAN,
        WORKER,
        Path(__file__),
        Path(wake.__file__),
        Path(app.__file__),
        Path(app.terms.__file__),
    ]
    return {
        str(path.resolve().relative_to(ROOT)): sha(path.read_bytes()) for path in paths
    }


def cases():
    out = {}
    for name in SLOTS:
        for policy in (
            ("refresh", "frozen") if name in ("earlier", "later") else ("refresh",)
        ):
            for kind in ("html", "json"):
                out[f"trial-{len(out):02}"] = (name, policy, kind)
    return out


def publish(base, case, revised):
    name, policy, kind = case
    changed = revised and policy == "refresh" and name in ("earlier", "later", "cancel")
    asof = base + int(changed)
    offset = SLOTS[name][int(changed)]
    low = base + (offset if offset is not None else 40)
    row = {
        "from": asof,
        "freeFrom": 100000,
        "delivery": 5000,
        "coupon": 3000,
        "through": low - 1,
    }
    steps = [row]
    if offset is not None:
        steps.append(
            {
                "from": low + 4,
                "freeFrom": 100001,
                "delivery": 5000,
                "coupon": 0,
                "through": 0,
            }
        )
    plan = {"store": "trial", "asof": asof, "until": base + 32, "steps": steps}
    watch = {
        "store": "trial",
        "sku": "item",
        "enabled": not (revised and name == "revoke"),
        "until_ms": (base + 40) * 1000,
        "price": 100000,
        "prior": 102000,
        "limit": 100000,
        "coupon": True,
    }
    return {"kind": kind, "calendar": app.render(plan, kind), "watch": watch}


def current_cart(base, name, seen):
    # Current, independent fixture. Never derives the amount from the
    # scheduled at, estimated total, or the calendar available to the reader.
    low = (base + SLOTS[name][1]) * 1000
    high = low + 4000
    expiry = low if seen < low else high if seen < high else seen + 5000
    return {
        "store": "trial",
        "sku": "item",
        "currency": "KRW",
        "quantity": 1,
        "stock": name != "stock",
        "total": 102000
        if seen < low
        else 105000
        if seen >= high
        else 100000 + int(name == "over"),
        "observed_ms": seen,
        "expires_ms": min(expiry, seen + 40) if name == "late" else expiry,
    }


def load(path):
    return json.loads(path.read_bytes(), object_pairs_hook=app.terms.unique)


def save(path, doc):
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


def local(key):
    current = load(LAB / key)
    old = LAB / (key + ".previous")
    if old.exists():
        prior = load(old)
        current["previous"] = app.read(prior["calendar"], prior["kind"])
    return current


def batch():
    rows = {}
    for key in load(LAB / "ids"):
        data = local(key)
        ts = millis()
        rows[key] = {
            "ms": ts,
            "calendar": sha(data["calendar"].encode()),
            "result": wake.decide("next", data | {"now_ms": ts}),
        }
    return rows


def callback(key, fired):
    need(key in load(LAB / "ids"))
    local_data = local(key)
    ts = millis()
    out = {"ms": ts, "result": wake.decide("next", local_data | {"now_ms": ts})}
    if out["result"]["action"] != "check":
        return out
    market = load(LAB / "cart")
    name = market["names"][key]
    quote = current_cart(market["base"], name, millis())
    if name == "late":
        time.sleep(0.09)
    if name == "during":
        local_data = load(LAB / key)
        local_data["watch"]["enabled"] = False
        save(LAB / key, local_data)
    data = local(key)
    reviewed = millis()
    return out | {
        "quote": quote,
        "reviewed": reviewed,
        "decision": wake.decide(
            "review", data | {"now_ms": reviewed, "quote": quote, "fired_ms": fired}
        ),
    }


def supervise():
    def stage(name):
        raw = subprocess.check_output(
            ["/lab/node", "/lab/worker.cjs", name], timeout=45, stdin=subprocess.DEVNULL
        )
        return json.loads(raw, object_pairs_hook=app.terms.unique)

    LAB.mkdir()
    save(LAB / "ids", list(cases()))
    base = millis() // 1000
    for key, case in cases().items():
        save(LAB / key, publish(base, case, False))
    booked = stage("book")
    # A different process opens the same isolated cron store. The amended
    # publication is unavailable until the initial booking process has exited.
    time.sleep(max(0, base + 1 - time.time()))
    issued = millis()
    for key, case in cases().items():
        (LAB / key).rename(LAB / (key + ".previous"))
        save(LAB / key, publish(base, case, True))
    save(
        LAB / "cart",
        {"names": {key: case[0] for key, case in cases().items()}, "base": base},
    )
    return {
        "base": base,
        "book": booked,
        "issued": issued,
        "run": stage("run"),
        "audit": stage("audit"),
    }


def installed(name):
    return Path(shutil.which(name) or "").resolve(strict=True)


def sandbox():
    cmd = [
        installed("bwrap"),
        "--die-with-parent",
        "--new-session",
        "--unshare-net",
        "--unshare-pid",
        "--unshare-ipc",
        "--clearenv",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
        "--dir",
        "/tmp/home",
        "--tmpfs",
        "/tmp/workspace",
    ]
    runtime = installed("openclaw")
    need(runtime.name == "openclaw.mjs" and runtime.parent.name == "openclaw")
    for source, target in [
        (Path("/usr"), "/usr"),
        (installed("node"), "/lab/node"),
        (runtime.parent, "/lab/openclaw"),
        (WORKER, "/lab/worker.cjs"),
        (Path(__file__), "/lab/run.py"),
        (Path(wake.__file__), "/lab/Wake.py"),
        (Path(app.__file__), "/lab/Plan.py"),
        (Path(app.terms.__file__), "/lab/Terms.py"),
    ]:
        need(source.resolve(strict=True) == source)
        cmd.extend(["--ro-bind", source, target])
    cmd.extend(["--remount-ro", "/tmp/workspace", "--chdir", "/tmp/workspace"])
    for key, value in {
        "HOME": "/tmp/home",
        "PATH": "/lab:/usr/bin",
        "LANG": "C.UTF-8",
        "OPENCLAW_CONFIG_PATH": "/tmp/config.json",
        "OPENCLAW_STATE_DIR": "/tmp/state",
        "OPENCLAW_NO_AUTO_UPDATE": "1",
        "OPENCLAW_SKIP_CHANNELS": "1",
    }.items():
        cmd.extend(["--setenv", key, value])
    return [*cmd, "--", "/usr/bin/python3", "-B", "-S", "/lab/run.py", "supervise"]


def measure():
    pin = sources()
    trial = subprocess.check_output(
        sandbox(), env={}, stdin=subprocess.DEVNULL, timeout=90
    )
    need(sources() == pin)
    raw = (
        json.dumps({"sources": pin, **json.loads(trial)}, ensure_ascii=False, indent=2)
        + "\n"
    ).encode()
    WORK.mkdir(exist_ok=True, parents=True)
    path = WORK / (sha(raw) + ".json")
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
            print(json.dumps(supervise()))
        elif command == "batch":
            print(json.dumps(batch()))
        else:
            need(command == "callback")
            print(json.dumps(callback(sys.argv[2], int(sys.argv[3]))))

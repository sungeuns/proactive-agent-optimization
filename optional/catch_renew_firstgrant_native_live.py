"""Measure parallel guest requests in two disposable WooCommerce installations."""

import json
import socket
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstcover_native_live as base

HERE = Path(__file__).resolve().parent
runtime = base.runtime
ROOT = runtime.ROOT
PLAN = ROOT / "research/catch-renew-firstgrant-native-plan.ko.md"
RUNNER = HERE / "catch_renew_firstgrant_native_run.sh"
HOOK = HERE / "catch_renew_firstgrant_native.php"
ZONES = ("UTC", "Asia/Seoul")
HIGH = (20000, 4, 4)
CASES = (
    ("budget", (5000, 4, 4), None),
    ("stockA", (20000, 1, 4), None),
    ("stockB", (20000, 4, 1), None),
    ("mixed", (12500, 3, 2), None),
    ("all", HIGH, None),
    ("cutStock", HIGH, (20000, 4, 1)),
    ("cutBudget", HIGH, (4999, 4, 4)),
    ("sold", HIGH, (20000, 0, 4)),
    ("startTogether", (5000, 4, 4), None),
)
EXTRA = (
    ("repeat", (5000, 4, 4), None),
    ("expire", (5000, 4, 4), None),
    ("after", HIGH, None),
)


def need(ok):
    if not ok:
        raise ValueError("Unexpected campaign ledger evidence")


def sources():
    files = [
        Path(__file__),
        HOOK,
        PLAN,
        RUNNER,
        Path(base.__file__),
        base.HOOK,
        Path(base.previous.__file__),
        Path(base.previous.previous.__file__),
        HERE / "catch_renew_firstinbox_store.php",
        Path(runtime.__file__),
        HERE / "woo/bootstrap.php",
    ]
    return {
        str(path.relative_to(ROOT)): sha256(path.read_bytes()).hexdigest()
        for path in files
    }


def prepare(folder):
    base.prepare(folder)
    path = folder / "store.php"
    text = path.read_text()
    for a, b in [
        (
            "require __DIR__.'/firstcover.php';",
            "require __DIR__.'/firstcover.php';\nrequire __DIR__.'/firstgrant.php';",
        ),
        (
            "if ($input['op']!=='basket') fc_reply($input,$result,$cart);",
            "if ($input['op']==='fg_request') ow_reply(fg_request($input,$result,$cart));\n    if ($input['op']!=='basket') fc_reply($input,$result,$cart);",
        ),
    ]:
        need(text.count(a) == 1)
        text = text.replace(a, b)
    path.write_text(text)
    (folder / "firstgrant.php").write_bytes(HOOK.read_bytes())
    path = folder / "firstcover.php"
    text = path.read_text()
    need(text.count("get_option(fc_name())") == 2)
    path.write_text(text.replace("get_option(fc_name())", "fg_policy(fc_name())"))


def tick():
    return time.time_ns() // 1000


def schedule(zone):
    pairs = [(*case, locked) for case in CASES for locked in (False, True)] + [
        (*case, True) for case in EXTRA
    ]
    return pairs if zone == "UTC" else pairs[::-1]


def wave(ask, pool, cid, case):
    name, initial, change, locked = case
    ttl = 4000 if name == "expire" else 10000

    def run(op, **arg):
        return ask("firstinbox", op=op, cid=cid, **arg)

    def key(i):
        return cid * 10 + i

    def issue(i, worker=None):
        return run(
            "fg_request",
            worker=worker,
            free=name == "startTogether",
            locked=locked,
            key=key(i),
            ttl=ttl,
        )

    def batch(fn):
        return list(pool.map(fn, range(4)))

    def carts():
        return batch(lambda i: run("covered", key=key(i)))

    def raise_rate():
        return run("rates", threshold=110001, fee=5000)

    entry = {
        "name": name,
        "cid": cid,
        "locked": locked,
        "ttl": ttl,
        "init": run("fg_init", limits=initial),
    }
    entry["prime"] = batch(lambda i: run("basket", key=key(i), slots=[0, 1]))
    workers = [pool.submit(issue, 0 if name == "repeat" else i, i) for i in range(4)]
    expiry = time.monotonic() + 15
    prefix = runtime.HERE / f"wave-{cid}"
    while not all(Path(f"{prefix}-{i}").is_file() for i in range(4)):
        for future in workers:
            if future.done():
                future.result()
                raise RuntimeError("Unexpected early exit")
        need(time.monotonic() < expiry)
        time.sleep(0.002)
    if change:
        entry["adjust"] = run("fg_edit", limits=change)
    unlock = tick() + 25000
    entry["unlock"] = unlock
    tmp = Path(f"{prefix}-next")
    tmp.write_text(str(unlock))
    tmp.replace(Path(f"{prefix}-go"))
    entry["requests"] = [f.result() for f in workers]
    entry["issued"] = run("fg_state")
    if name in ("expire", "repeat"):
        winner = next(
            i for i, r in enumerate(entry["requests"]) if r["decision"] == "granted"
        )
        if name == "repeat":
            winner = 0
        loser = (winner + 1) % 4
        entry["again"] = [issue(winner), issue(loser)]
    if name == "after":
        entry["decline"] = run("fg_edit", limits=[20000, 1, 4])
    entry["raised"] = raise_rate()
    entry["view"] = carts()
    entry["afterView"] = run("fg_state")
    if name == "after":
        entry["trim"] = run("fg_trim")
        entry["limited"] = carts()
        entry["return"] = run("fg_edit", limits=HIGH)
        entry["restored"] = carts()
    if name == "expire":
        end = entry["issued"]["entries"][0][2]
        time.sleep(max(0, (end + 30 - tick() // 1000) / 1000))
        entry["expired"] = carts()
        entry["empty"] = run("fg_state")
        entry["reset"] = run("rates", threshold=110000, fee=5000)
        entry["next"] = [issue(winner), issue(loser)]
        entry["raisedAgain"] = raise_rate()
        entry["reissued"] = carts()
    entry["final"] = run("fg_state")
    return entry


def study(ask, zone):
    data = {
        "version": ask("versions"),
        "seed": ask("firstinbox", op="seed", prices=[60000, 50000]),
        "engines": ask("firstinbox", op="fg_create"),
        "waves": [],
    }
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i, case in enumerate(schedule(zone), 1):
            row = wave(ask, pool, i, case)
            data["waves"].append(row)
            print(
                zone,
                i,
                case[0],
                case[3],
                len(row["issued"]["active"]),
                file=sys.stderr,
                flush=True,
            )
    data["orders"] = ask("firstinbox", op="end")[0]
    return data


def store(zone):
    need(Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")])
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        prepare(folder)
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
        ):
            return study(ask, zone)


if __name__ == "__main__":
    record = {"sources": sources(), "stores": [store(tz) for tz in ZONES]}
    need(sources() == record["sources"])
    print(json.dumps(record, indent=2))

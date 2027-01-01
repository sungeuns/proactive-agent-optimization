"""Paired campaigns share two SKUs and a common stock lock, not a funding pool."""

import json
import socket
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstgrant_native_live as single

runtime, need = single.runtime, single.need
ROOT = runtime.ROOT
PLAN = ROOT / "research/catch-renew-firstgrant-native-shared-plan.ko.md"
RUNNER = single.HERE / "catch_renew_firstgrant_native_shared_run.sh"
CASES = (
    ("first", 1, 4, 10000, 10000),
    ("second", 4, 1, 10000, 10000),
    ("both", 2, 2, 10000, 10000),
    ("room", 4, 4, 10000, 10000),
    ("separate", 4, 4, 20000, 0),
    ("split", 4, 4, 5000, 5000),
)


def sources():
    files = [Path(__file__), PLAN, RUNNER]
    return single.sources() | {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in files
    }


def prepare(folder):
    single.prepare(folder)
    path = folder / "firstgrant.php"
    code = path.read_text()
    for a, b in [
        (
            "$check=fg_tick();",
            """ib_ok($in['locked'] && $cid>0);
    $sibling=($cid%2===1)?$cid+1:$cid-1;
    $other=$in['pooled']?count(fg_active_rows($sibling,true)):0;
    $check=fg_tick();""",
        ),
        (
            "$taken>=fg_cap($limits)",
            "$taken>=fg_cap($limits) || $taken+$other>=min($limits[1],$limits[2])",
        ),
        ("'taken','check','decision'", "'taken','other','check','decision'"),
    ]:
        need(code.count(a) == 1)
        code = code.replace(a, b)
    path.write_text(code)


def schedule(zone):
    pairs = [(*c, pooled) for c in CASES for pooled in (False, True)]
    return pairs if zone == "UTC" else pairs[::-1]


def wave(ask, pool, j, case):
    label, a, b, krw1, krw2, pooled = case

    def cid(idx):
        return 2 * j + 1 + idx // 2

    def key(idx):
        return 1000 + 4 * j + idx

    def api(idx, op, **kw):
        return ask("firstinbox", op=op, cid=cid(idx), **kw)

    def issue(i):
        return api(
            i,
            "fg_request",
            key=key(i),
            worker=i,
            ttl=10000,
            locked=True,
            pooled=pooled,
            free=False,
        )

    def marker(idx, suffix):
        return runtime.HERE / f"wave-{cid(idx)}-{suffix}"

    row = {"name": label, "pooled": pooled}
    row["init"] = [
        api(i * 2, "fg_init", limits=[budget, a, b])
        for i, budget in enumerate((krw1, krw2))
    ]
    row["prime"] = list(
        pool.map(lambda i: api(i, "basket", key=key(i), slots=[0, 1]), range(4))
    )
    workers = [pool.submit(issue, i) for i in range(4)]
    until = time.monotonic() + 15
    while not all(marker(i, i).is_file() for i in range(4)):
        for w in workers:
            if w.done():
                w.result()
                raise RuntimeError("Early completion")
        need(time.monotonic() < until)
        time.sleep(0.002)
    unlock = single.tick() + 25000
    row["unlock"] = unlock
    for i in (0, 2):
        tmp = marker(i, "next")
        tmp.write_text(str(unlock))
        tmp.replace(marker(i, "go"))
    row["requests"] = [w.result() for w in workers]
    row["raised"] = api(0, "rates", threshold=110001, fee=5000)
    row["view"] = list(pool.map(lambda i: api(i, "covered", key=key(i)), range(4)))
    row["final"] = [api(i, "fg_state") for i in (0, 2)]
    return row


def store(zone):
    need(Path.cwd() == Path("/lab") and socket.if_nameindex() == [(1, "lo")])
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        prepare(folder)
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
            ThreadPoolExecutor(max_workers=4) as pool,
        ):
            data = {
                "version": ask("versions"),
                "seed": ask("firstinbox", op="seed", prices=[60000, 50000]),
                "engines": ask("firstinbox", op="fg_create"),
                "waves": [],
            }
            for i, case in enumerate(schedule(zone)):
                row = wave(ask, pool, i, case)
                data["waves"].append(row)
            data["orders"] = ask("firstinbox", op="end")[0]
            return data


if __name__ == "__main__":
    data = {"sources": sources(), "stores": [store(tz) for tz in single.ZONES]}
    need(data["sources"] == sources())
    print(json.dumps(data, indent=2))

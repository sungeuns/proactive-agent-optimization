"""Couple temporary cart grants with synthetic WooCommerce draft reservations."""

import json
import socket
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstgrant_native_live as base

runtime, need, ROOT = base.runtime, base.need, base.ROOT
HERE = base.HERE
HOOK = HERE / "catch_renew_firstrecall_native.php"
PLAN = ROOT / "research/catch-renew-firstrecall-native-plan.ko.md"
RUNNER = HERE / "catch_renew_firstrecall_native_run.sh"
CASES = {"none": [], "a3": [[3, 0]], "b2": [[0, 2]], "both": [[2, 3]], "a4": [[4, 0]]}
EXTRA = {
    "withdraw": [[3, 0]],
    "expire": [[3, 0]],
    "partial": [[0, 2], [3, 3]],
    "later": [[3, 0], [1, 0]],
}
MODES = ("fixed", "drop", "pause")


def sources():
    files = [Path(__file__), HOOK, PLAN, RUNNER]
    return base.sources() | {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in files
    }


def prepare(folder):
    base.prepare(folder)
    temp = folder / "firstgrant.php"
    text = temp.read_text()
    source = "return ($row && !$row['revoked']) ? $row : false;"
    need(text.count(source) == 1)
    temp.write_text(
        text.replace(
            source,
            """global $wpdb;
    if (!$row || $row['revoked']) return false;
    $flag=$wpdb->get_var($wpdb->prepare('SELECT suspended FROM fg_slot WHERE n=%d',$row['n']));
    return $flag==='0' ? $row : false;""",
        )
    )
    p = folder / "store.php"
    text = p.read_text()
    old = "require __DIR__.'/firstgrant.php';"
    need(text.count(old) == 1)
    p.write_text(text.replace(old, old + "\nrequire __DIR__.'/firstrecall.php';"))
    (folder / "firstrecall.php").write_bytes(HOOK.read_bytes())


def schedule(zone):
    cases = [
        (name, mode, blockers) for name, blockers in CASES.items() for mode in MODES
    ]
    cases.extend(
        (name, mode, blockers)
        for name, blockers in EXTRA.items()
        for mode in (["drop", "pause"] if name == "partial" else ["pause"])
    )
    return cases if zone == "UTC" else cases[::-1]


def wave(ask, pool, cid, plan):
    name, mode, blockers = plan
    ttl = 4000 if name == "expire" else 10000
    first = 10 * cid

    def run(op, **kwargs):
        return ask("firstinbox", op=op, cid=cid, **kwargs)

    def carts():
        return list(pool.map(lambda i: run("covered", key=first + i), range(4)))

    def current(probe=True):
        phase = {"refresh": run("fr_refresh", mode=mode), "views": carts()}
        if probe:
            phase["probe"] = run("fr_probe")
        return phase

    result = {
        "cid": cid,
        "case": name,
        "mode": mode,
        "init": run("fg_init", limits=base.HIGH),
    }
    result["prime"] = list(
        pool.map(lambda i: run("basket", key=first + i, slots=[0, 1]), range(4))
    )
    requests = [
        run("fg_request", worker=None, free=False, locked=True, ttl=ttl, key=first + i)
        for i in range(4)
    ]
    result.update(
        requests=requests,
        raised=run("rates", threshold=110001, fee=5000),
        shown=carts(),
    )
    result["open"] = run("fr_open", lines=[[1, 1]] * 4 + blockers)
    if blockers:
        result["blocker"] = run("fr_hold", k=4)
    result["first"] = current()
    if name == "withdraw":
        result["withdrawn"] = run("fr_withdraw", n=requests[2]["record"]["n"])
    elif name == "expire":
        last = requests[-1]["record"]["until_ms"]
        time.sleep(max(0, (last + 30 - base.tick() // 1000) / 1000))
    elif name == "later":
        result["next"] = run("fr_hold", k=5)
        result["unseen"] = {"state": run("fr_state"), "probe": run("fr_probe")}
        result["checked"] = current()
    elif name == "partial":
        old = set(runtime.HERE.glob("draft-*-paused"))
        worker = pool.submit(run, "fr_hold", k=5, stall=True)
        until = time.monotonic() + 10
        while not (found := set(runtime.HERE.glob("draft-*-paused")) - old):
            need(time.monotonic() < until)
            if worker.done():
                worker.result()
                raise RuntimeError("Missing hold barrier")
            time.sleep(0.003)
        need(len(found) == 1)
        try:
            result["mid"] = current(False)
        finally:
            marker = found.pop()
            marker.with_name(marker.name.replace("paused", "go")).touch()
        result["stalled"] = worker.result()
        result["rollback"] = current()
    result["release"] = run("fr_clear", close=False)
    result["after"] = current()
    result["close"] = run("fr_clear", close=True)
    return result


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
                "setup": ask("firstinbox", op="fr_create"),
                "waves": [],
            }
            for i, t in enumerate(schedule(zone), 1):
                row = wave(ask, pool, i, t)
                data["waves"].append(row)

                def test(key, row=row):
                    return [
                        (v["saved"], v["ok"], v["cart"][6][-1])
                        for v in row[key]["views"]
                    ]

                print(
                    zone,
                    i,
                    *t[:2],
                    test("first"),
                    test("after"),
                    file=sys.stderr,
                    flush=True,
                )
            data["orders"] = ask("firstinbox", op="end")
            return data


if __name__ == "__main__":
    record = {"sources": sources(), "stores": [store(zone) for zone in base.ZONES]}
    need(record["sources"] == sources())
    print(json.dumps(record, separators=(",", ":")))

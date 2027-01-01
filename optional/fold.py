"""Compare one publication and four local observers in two disposable timed stores."""

import argparse
import hashlib
import json
import os
import queue
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from tools.sale_times import require, unique

from . import fold_store as lab

tray = lab.tray
OUT = tray.OUT.with_name("fold.json")
PLAN = OUT.parents[1].parent / "research/fold-plan.ko.md"
PIN = "8639b0a111b8a63dede446cd1193835b8c0adb59c4ec16b89823208c92ce92ba"
CASES = {
    "room": 2000,
    "short": 1000,
    "host": 1200,
    "equal": 1500,
    "narrow": 1500,
    "zip": 1500,
    "changed": 2000,
}
PATHS = ["hs", "jb", "hb", "js"]
ITEMS = list(tray.SKUS)
clock = tray.bounds_store.clock


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@contextmanager
def observer(
    *,
    fare=False,
    late=False,
    zone=False,
    refresh=False,
    pair=False,
    switch=False,
    stamp=False,
    dispatch=False,
    still=False,
    gauge=False,
    edges=False,
    gauge_fit=False,
    basis=False,
    rebound=False,
    stow=False,
    sieve=False,
    booth=False,
    signpost=False,
    doorway=False,
    bookmark=False,
    bookmark_screen=False,
    allowance=False,
    recheck_rank=False,
    roster=False,
):
    node = shutil.which("node")
    require(node and Path(node).is_absolute())
    env = {
        "LANG": "C.UTF-8",
        **{
            k: os.environ[k]
            for k in ("HOME", "PATH", "NODE_PATH", "PLAYWRIGHT_BROWSERS_PATH")
            if k in os.environ
        },
    }
    scripts = [
        name
        for flag, name in (
            (fare, "fare.cjs"),
            (late, "fare_late.cjs"),
            (zone, "zone.cjs"),
            (refresh, "zone_refresh.cjs"),
            (pair, "zone_pair.cjs"),
            (switch, "switch.cjs"),
            (stamp, "stamp_screen.cjs"),
            (dispatch, "dispatch_screen.cjs"),
            (still, "still_screen.cjs"),
            (gauge, "gauge_screen.cjs"),
            (edges, "gauge_edges.cjs"),
            (gauge_fit, "gauge_fit.cjs"),
            (basis, "basis.cjs"),
            (rebound, "rebound.cjs"),
            (stow, "stow_screen.cjs"),
            (sieve, "sieve.cjs"),
            (booth, "booth_wire.cjs"),
            (signpost, "signpost.cjs"),
            (doorway, "doorway.cjs"),
            (bookmark, "bookmark.cjs"),
            (bookmark_screen, "bookmark_screen.cjs"),
            (allowance, "allowance.cjs"),
            (recheck_rank, "recheck_rank.cjs"),
            (roster, "roster_screen.cjs"),
        )
        if flag
    ]
    require(len(scripts) <= 1)
    script = Path(__file__).with_name(scripts[0] if scripts else "fold.cjs")
    with subprocess.Popen(
        [node, script, "--lab"],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as p:
        try:
            lock = threading.Lock()
            inbox = queue.Queue()

            def listen():
                for line in p.stdout:
                    inbox.put(line)
                inbox.put(None)

            thread = threading.Thread(target=listen, daemon=True)
            thread.start()

            def send(obj):
                with lock:
                    p.stdin.write(json.dumps(obj, separators=(",", ":")) + "\n")
                    p.stdin.flush()

            def get():
                line = inbox.get(timeout=24)
                require(line, "Missing lab result")
                return json.loads(line, object_pairs_hook=unique)

            version = get()["ready"]
            yield version, send, get
            send(None)
            p.stdin.close()
            require(p.wait(timeout=10) == 0)
            thread.join(timeout=5)
        finally:
            if p.poll() is None:
                p.terminate()
                # A browser signal handler can leave stdin open and the reader
                # thread blocked. End our child before Popen closes its pipes.
                try:
                    p.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()


def reference(sale, fee=3000):
    return [
        [s, str(n), str(n + fee if sale else n)]
        for s, p in zip(ITEMS, tray.PRICES, strict=True)
        for n in [p if sale else 110000]
    ]


def session(reverse, cases=CASES, paths=None):
    with (
        lab.store() as (ask, ids, cli),
        observer() as (browser, send, get),
        ThreadPoolExecutor(4) as pool,
    ):
        numbers = [ids[k] for k in ITEMS]
        data = {
            "reverse": reverse,
            "versions": ask("versions"),
            "chromium": browser,
            "cases": {},
        }
        for kind in reversed(cases) if reverse else cases:
            order = paths[kind] if paths else PATHS
            if reverse:
                order = order[::-1]
            duration = cases[kind]
            fee = 6000 if kind == "changed" else 3000
            require(ask("terms", cost=3000, threshold=100000)["fee"] == 3000)
            initial = cli(numbers)
            before = tray.quote(ask, ITEMS)
            require(before == reference(False))
            registered = clock()
            end = (registered // 1000 + 7) * 1000
            start = end - duration
            begun = lab.begin(ask, end)
            current = cli(numbers)
            if fee != 3000:
                require(ask("terms", cost=fee, threshold=100000)["fee"] == fee)
            live = tray.quote(ask, ITEMS)
            require(live == reference(True, fee))
            ready = clock()
            require(start - ready > 350)
            send(
                {
                    "initial": initial,
                    "current": current,
                    "items": ITEMS,
                    "registeredAt": registered,
                    "start": start,
                    "duration": duration,
                    "paths": order,
                    "kind": kind,
                }
            )

            def actual(path):
                requested = clock()
                rows = tray.quote(ask, ITEMS)
                finished = clock()
                send({"id": path, "rows": rows})
                return [requested, finished, rows]

            jobs = {}
            while True:
                msg = get()
                if "done" in msg:
                    require(msg == {"done": True} and clock() >= end)
                    carts = {key: jobs[key].result() for key in order if key in jobs}
                    send({"end": True})
                    break
                require(
                    set(msg) == {"id", "skus"}
                    and msg["skus"] == ITEMS
                    and msg["id"] in order
                    and msg["id"] not in jobs
                )
                jobs[msg["id"]] = pool.submit(actual, msg["id"])
            result = get()["record"]
            late = clock()
            finished = lab.finish(ask, end)
            after = tray.quote(ask, ITEMS)
            require(after == reference(False))
            case = dict(
                start=start,
                end=end,
                registered=registered,
                ready=ready,
                late=late,
                begun=begun,
                finished=finished,
                before=before,
                live=live,
                after=after,
                carts=carts,
                **result,
            )
            data["cases"][kind] = case
            print(
                reverse,
                kind,
                [
                    (
                        r["id"],
                        len(r["screen"]["writes"]),
                        len(r["calls"]),
                        len(r["saves"]),
                        r["screen"]["maxGap"],
                    )
                    for r in case["results"]
                ],
                flush=True,
            )
        data["orders"] = ask("orders")["count"]
        return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", action="store_true")
    args = parser.parse_args()
    if args.capture:
        require(not OUT.exists())
        result = {"plan": digest(PLAN), "stores": [session(False), session(True)]}
        with OUT.open("x") as f:
            json.dump(result, f, separators=(",", ":"), ensure_ascii=False)
            f.write("\n")
    require(args.capture or digest(OUT) == PIN)
    print(digest(OUT))


if __name__ == "__main__":
    main()

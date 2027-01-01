"""Recheck the same local seller before publication, with final and late edits."""

import argparse
import json
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from itertools import product
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require, unique

from . import fold, meter_cli, meter_probe, zone
from . import zone_store as z
from .fold import clock, digest

OUT = zone.OUT.with_name("zone-refresh.json")
PLAN = zone.PLAN.with_name("zone-refresh-plan.ko.md")
PIN = "95f6b90c29c3134e7c6f21325ebcc361190981c33a2c67c7b1ff877dac8e7911"
CASES = {
    "down": (3000, 6000, 3000, 3000),
    "up": (6000, 3000, 6000, 6000),
    "same": (3000, 6000, 6000, 6000),
    "laterDown": (3000, 6000, 6000, 3000),
    "laterUp": (6000, 3000, 3000, 6000),
}


@contextmanager
def seller():
    # Reuse the lab's private CLI bootstrap, never an operator's wp-config.
    lab = meter_probe.store
    state = {}

    @contextmanager
    def runtime():
        with lab(with_runtime=True) as (ask, ids, cli, context):
            state.update(context)
            yield ask, ids, cli

    with patch.object(meter_probe, "store", runtime), z.store() as (ask, ids, cli):
        root = state["root"]
        meter_cli.wrapper(root)
        site = root / "wordpress"
        cfg = site / "wp-config.php"
        baseline = root / "normal.json"
        env = state["env"] | {
            "PATH": str(root) + ":" + state["env"]["PATH"],
            "LANG": "C.UTF-8",
        }
        node = shutil.which("node")
        require(node and Path(node).is_absolute())

        def publish(end):
            args = [
                node,
                meter_cli.SCRIPT.with_name("zone_publish.cjs"),
                baseline,
                site,
                "shop",
                "winter",
                "1",
                str(end),
                "--both",
                "--approve",
            ]
            with cfg.open("x") as handle:
                handle.write(meter_probe.CONFIG)
            try:
                t = clock()
                p = subprocess.run(
                    args,
                    env=env,
                    cwd=root,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    check=True,
                    timeout=35,
                )
                finish = clock()
                docs = json.loads(p.stdout, object_pairs_hook=unique)
                require(set(docs) == {"html", "json"})
                return {"start": t, "finish": finish, "docs": docs}
            finally:
                cfg.unlink()

        yield ask, ids, cli, baseline, publish


def session(reverse):
    paths = list(product(("first", "checked"), ("html", "json")))
    if reverse:
        paths.reverse()
    with (
        seller() as (ask, ids, cli, baseline, publish),
        fold.observer(refresh=True) as (browser, send, get),
        ThreadPoolExecutor(4) as pool,
    ):
        shop = {
            "versions": ask("versions"),
            "browser": browser,
            "reverse": reverse,
            "cases": {},
        }
        for key in reversed(CASES) if reverse else CASES:
            base, first, second, last = CASES[key]

            def change(value, a=base):
                return z.set_terms(ask, (a, 100000), (value, 100000))

            change(first)
            initial = z.export(cli, [ids[s] for s in z.SKUS])
            original = z.quote(ask, z.SKUS, "63122")
            require(original == zone.expected(initial["zones"]["63122"], True))
            with baseline.open("x") as f:
                json.dump(initial, f, ensure_ascii=False)
            registered = clock()
            end = (registered // 1000 + 10) * 1000
            at = end - 3500
            z.begin(ask, end)
            one = publish(end)
            changed = change(second)
            two = publish(end)
            baseline.unlink()
            current = change(last)
            truth = z.quote(ask, z.SKUS, "63122")
            ready = clock()
            require(ready + 400 < at and truth == zone.expected(current["63122"]))
            publications = {"first": one, "checked": two}
            send(
                {
                    "publications": publications,
                    "at": at,
                    "end": end,
                    "registeredAt": registered,
                    "paths": paths,
                }
            )
            jobs = {}

            def reply(k, items):
                start = clock()
                rows = z.quote(ask, items, "63122")
                finish = clock()
                send({"key": k, "rows": rows})
                return [start, finish, rows]

            while True:
                msg = get()
                if msg == {"done": True}:
                    break
                k = msg["key"]
                require(k not in jobs and len(msg["items"]) == 1)
                jobs[k] = pool.submit(reply, k, msg["items"])
            require(clock() >= end and len(jobs) == 4)
            carts = {k: j.result() for k, j in jobs.items()}
            send({"end": True})
            results = get()
            z.finish(ask, end)
            after = z.quote(ask, z.SKUS, "63122")
            require(after == original)
            shop["cases"][key] = {
                "registered": registered,
                "end": end,
                "at": at,
                "initial": initial,
                "original": original,
                "publications": publications,
                "changed": changed,
                "current": current,
                "truth": truth,
                "ready": ready,
                "carts": carts,
                "after": after,
                **results,
            }
            print(
                reverse,
                key,
                [
                    (r["when"], r["id"], (r["display"] or {}).get("item"))
                    for r in results["screens"]
                ],
                two["finish"] - two["start"],
                flush=True,
            )
        shop["orders"] = ask("orders")["count"]
        return shop


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", action="store_true")
    args = parser.parse_args()
    if args.capture:
        require(not OUT.exists())
        data = {"plan": digest(PLAN), "stores": [session(False), session(True)]}
        with OUT.open("x") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
            f.write("\n")
    require(args.capture or digest(OUT) == PIN)
    require(
        json.loads(OUT.read_bytes(), object_pairs_hook=unique)["plan"] == digest(PLAN)
    )
    print(digest(OUT))


if __name__ == "__main__":
    main()

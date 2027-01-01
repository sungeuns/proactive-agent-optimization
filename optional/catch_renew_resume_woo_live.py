"""Isolated CLI-only collector, separate guest carts and a synchronized writer."""

import json
import os
import socket
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import catch_renew_clerk_live as prior
from .catch_renew_shelfstart_woo_live import SKUS, need

HERE = Path(__file__).resolve().parent
APP = HERE.parent / "tools/offerwatch_renew_resume_woo.php"
stamp = time.monotonic_ns


def exercise(home, repeat, probe):
    keys = SKUS[:: -1 if repeat else 1]
    zone = "63122" if repeat else "04524"
    with prior.store(home) as (ask, call), ThreadPoolExecutor(max_workers=3) as pool:
        shelf = (HERE / "catch_renew_shelfstart_woo.php").read_text()
        anchor = "if ($input['op']==='close')"
        step = (
            (HERE / "catch_renew_resume_woo_lab.php").read_text().removeprefix("<?php")
        )
        (home / "clerk.php").write_text(shelf.replace(anchor, step + "\n" + anchor))
        ids = ask("clerk", op="setup")
        report = {
            "versions": ask("versions"),
            "ids": ids,
            "zone": zone,
            "cli": call("--version").stdout.decode().strip(),
        }
        parts = {k: f"demo,{k},{zone},{ids[k]}\n" for k in keys}
        head = "shop,sku,zone,id\n"
        everything = "".join(parts.values())
        approval = home / "approved.csv"

        def export(rev, content=everything, hook=None):
            approval.write_text(head + content)
            prefix = [] if not hook else [f"--require={hook}"]
            start = stamp()
            p = call(*prefix, "eval-file", APP, approval, rev)
            end = stamp()
            if b"OfferWatch export held" not in p.stderr and p.returncode:
                print(
                    "unexpected error", p.returncode, p.stderr[-600:], file=sys.stderr
                )
            return {
                "start": start,
                "end": end,
                "csv": p.stdout.decode(),
                "exit": p.returncode,
                "held": b"OfferWatch export held" in p.stderr,
            }

        def carts(names):
            tasks = [
                pool.submit(ask, "clerk", op="cart", zone=zone, sku=k) for k in names
            ]
            return {k: f.result() for k, f in zip(names, tasks, strict=True)}

        def state(i):
            return ask(
                "clerk",
                op="change",
                prices={
                    k: (97000 if i == 1 else 95000 if i == 4 and k == "OW-B" else 96000)
                    for k in keys
                },
                rates={"04524": 4000 + int(i == 4), "63122": 4001 - int(i == 4)},
                out="OW-H" if i == 4 else None,
                reserve="OW-C" if i == 2 else None,
                extra="",
            )

        frames = report["frames"] = []
        for i in range(1, 5):
            setup = state(i)
            rev = f"r{i}"
            compare = not probe and (i == 2 or i == 3)

            def serial(revision):
                return [export(revision, parts[k]) for k in keys]

            if compare and (i == 2) != repeat:
                singles = serial(rev)
            batch = export(rev)
            if not batch["csv"]:
                raise RuntimeError(f"no batch at {i} {zone}, exit={batch['exit']}")
            if compare and (i == 2) == repeat:
                singles = serial(rev)
            frames.append(
                {
                    "revision": i,
                    "state": setup,
                    "batch": batch,
                    "single": singles if compare else None,
                    "cart": carts(keys[:1] if probe else keys),
                }
            )
            print(zone, i, len(batch["csv"]), flush=True, file=sys.stderr)
        report["races"] = []
        for kind in ("price", "reserve", "rate"):
            state(3)
            folder = home / kind
            folder.mkdir()
            hook = folder / "hook.php"
            hook.write_bytes((HERE / "catch_renew_resume_woo_hook.php").read_bytes())
            writer = pool.submit(
                ask, "clerk", op="write", kind=kind, zone=zone, dir=str(folder)
            )
            before = stamp()
            while not (folder / "ready").exists():
                need(stamp() - before < 8000000000)
                time.sleep(0.001)
            response = export("r5", hook=hook)
            wrote = writer.result()
            retry = export("r5")
            print(
                "overlap",
                zone,
                kind,
                response["exit"],
                retry["exit"],
                file=sys.stderr,
                flush=True,
            )
            report["races"].append(
                {
                    "kind": kind,
                    "response": response,
                    "writer": wrote,
                    "retry": retry,
                    "cart": carts(["OW-A", "OW-C"]),
                }
            )
        state(3)
        bad = report["bad"] = {}
        for name, content in (
            ("duplicate", everything + parts[keys[0]]),
            ("zone", everything.replace(zone, "12345")),
            ("sku", everything.replace("OW-A", "OW-X")),
            ("id", everything.replace(",10\n", ",9999\n")),
            ("partial", everything[:-1]),
        ):
            bad[name] = export("r6", content)
        bad["revision"] = export("r0")
        (home / "fee").touch()
        hook = home / "hook.php"
        hook.write_bytes((HERE / "catch_renew_resume_woo_hook.php").read_bytes())
        bad["fee"] = export("r6", hook=hook)
        for kind in ("private", "virtual", "orders", "hidden", "end"):
            ask("clerk", op="bad", sku=keys[-1], kind=kind)
            bad[kind] = export("r6")
        print(
            "held",
            [k for k, v in bad.items() if v["held"]],
            file=sys.stderr,
            flush=True,
        )
        if not probe:
            ask("clerk", op="bad", sku=keys[-1], kind="clear")
            expanded = ask("clerk", op="expanded")
            approved = [
                f"demo,{k},{zone},{expanded[k]}\n"
                for k in list(expanded)[:: -1 if repeat else 1]
            ]

            def individual():
                return [export("r7", v) for v in approved]

            if not repeat:
                one = individual()
            group = export("r7", "".join(approved))
            if repeat:
                one = individual()
            print(
                "expanded", zone, group["exit"], len(one), file=sys.stderr, flush=True
            )
            report["expanded"] = {"batch": group, "single": one, "ids": expanded}
        report["close"] = ask("clerk", op="close")
        return report


if __name__ == "__main__":
    need(
        socket.if_nameindex() == [(1, "lo")]
        and HERE == Path("/lab/optional")
        and not Path("/home").exists()
        and sys.argv[1:] in (["--probe"], ["--run"])
    )
    os.umask(0o077)
    probe = sys.argv[1] == "--probe"
    results = []
    for rep in range(1 if probe else 2):
        with tempfile.TemporaryDirectory() as tmp:
            results.append(exercise(Path(tmp), bool(rep), probe))
    print(json.dumps(results, separators=(",", ":")))

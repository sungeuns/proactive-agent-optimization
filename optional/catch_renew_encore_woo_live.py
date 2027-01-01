"""Networkless WP-CLI, Store API and ShelfStart experiment on one store."""

import json
import socket
import sys
import tempfile
import time
from pathlib import Path

from . import catch_renew_shelfstart_batch_live as batch
from .catch_renew_encore_woo_split import split

panel = batch.panel
need = panel.need


def run(home):
    with batch.prior.store(home) as (ask, call):
        batch.fixture(home)
        src = home / "clerk.php"
        src.write_text(
            src.read_text().split("ow_reply(match($input")[0]
            + Path(__file__)
            .with_suffix(".php")
            .with_name("catch_renew_encore_woo.php")
            .read_text()
            .removeprefix("<?php")
        )
        ids = ask("clerk", op="setup")
        data = {"ids": ids, "versions": ask("versions"), "frames": []}
        fixed = batch.approval(ids)
        early = batch.approval(ids[:-1])
        tail = batch.approval(ids[-1:])
        current = ids
        allow = home / "allow.csv"

        def collect(label, raw, rev):
            started = time.perf_counter_ns()
            allow.write_bytes(raw)
            row, packet = batch.load(
                call, allow, len(panel.approval(raw)), rev, "shared"
            )
            folder = home / label
            length = panel.publish(
                "start" if rev == 1 else "next", allow, folder, packet
            )
            row.update(
                bytes=length,
                elapsed=time.perf_counter_ns() - started,
                saved=panel.now(),
            )
            frame["reads"][label] = row

        def rejected(label, raw):
            allow.write_bytes(raw)
            folder = home / label
            folder.mkdir(mode=0o700)
            panel.atomic(folder / "approved.csv", fixed)
            panel.atomic(folder / "current.csv", archive)
            proc = call("eval-file", batch.PHP, allow, "5")
            try:
                panel.publish("next", allow, folder, proc.stdout)
            except ValueError:
                need((folder / "current.csv").read_bytes() == b"hold\n")
            else:
                raise ValueError("unexpected reuse")
            data[label] = [
                proc.returncode,
                len(proc.stdout),
                b"Batch: hold" in proc.stderr,
            ]

        for rev in range(1, 7):
            frame = {"reads": {}, "carts": []}
            data["frames"].append(frame)
            prices = [
                98000 if rev == 1 or (rev == 3 and i < 8) else 96000 for i in range(16)
            ]
            frame["edit"] = ask(
                "clerk",
                op="change",
                prices=prices,
                fee=4000 + int(rev == 5),
                held=int(rev == 5),
            )
            if rev <= 4:
                for name, raw in [("fixed", fixed), ("early", early), ("tail", tail)][
                    :: 1 if rev % 2 else -1
                ]:
                    collect(name, raw, rev)
            else:
                if rev == 5:
                    archive = (home / "fixed/current.csv").read_bytes()
                    rejected("reverse", batch.approval(ids[::-1]))
                    new = ask("clerk", op="replace")
                    data["new"] = new
                    current = ids[:-1] + [new]
                    rejected("removed", fixed)
                    approved = batch.approval(current[::-1])
                    rejected("changed", approved)
                    started = time.perf_counter_ns()
                    stable, fresh, history = split(fixed, approved, archive)
                    need(stable == early and fresh == batch.approval([new]))
                    dest = home / "retain"
                    dest.mkdir(mode=0o700)
                    panel.atomic(dest / "approved.csv", stable)
                    panel.atomic(dest / "current.csv", history)
                    data["fork_ns"] = time.perf_counter_ns() - started
                order = [
                    ("early", early, rev),
                    ("retain", stable, rev),
                    ("new", fresh, rev - 4),
                    ("restart", approved, rev - 4),
                ]
                for args in order[:: 1 if rev == 5 else -1]:
                    collect(*args)
            for sku, _ in current:
                frame["carts"].append(ask("clerk", op="guest", sku=sku, zip=batch.ZONE))
            print("stage", rev, file=sys.stderr, flush=True)

        zone = batch.approval(current).replace(b"63122", b"04524")
        need(split(fixed, zone, archive) == (None, zone, None))
        frame = {"reads": {}, "carts": []}
        data["other"] = frame
        collect("other", zone, 1)
        for sku, _ in current:
            frame["carts"].append(ask("clerk", op="guest", sku=sku, zip="04524"))
        data["end"] = ask("clerk", op="close")
        return data


if __name__ == "__main__":
    need(
        Path.cwd() == batch.ROOT
        and [k for _, k in socket.if_nameindex()] == ["lo"]
        and sys.argv[1:] == ["--run"]
    )
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(run(Path(tmp)), sort_keys=True, separators=(",", ":")))

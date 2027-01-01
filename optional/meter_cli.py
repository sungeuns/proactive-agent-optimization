"""Optional end-to-end seller command, with real local WP-CLI and SQLite restarts."""

import json
import shlex
import shutil
import sqlite3
import subprocess
import time
from pathlib import Path

from tools.sale_times import require

from . import meter_probe as lab

SCRIPT = lab.runtime.ROOT / "tools/meter_watch.cjs"


def wrapper(folder):
    base, _, php = lab.runtime.binaries()
    if base != Path("/usr"):
        php = [*php, "-d", "extension=phar", "-d", "extension=posix"]
    line = shlex.join(
        [
            str(s)
            for s in [
                *php,
                "-d",
                "allow_url_fopen=0",
                "-d",
                "memory_limit=512M",
                "-d",
                "display_errors=stderr",
                "-d",
                "sendmail_path=/bin/false",
                lab.PHAR,
            ]
        ]
    )
    with (folder / "wp").open("x") as file:
        file.write("#!/bin/sh\nexec " + line + ' "$@"\n')
    (folder / "wp").chmod(0o700)


def inspect(db):
    require(db.stat().st_mode & 0o077 == 0)
    connection = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
    try:
        require(connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)])
        [(raw,)] = connection.execute("SELECT value FROM latest").fetchall()
        return json.loads(raw)
    finally:
        connection.close()


def wait(expiry):
    time.sleep(max(0, (expiry + 20) / 1000 - time.time()))


def main():
    node = shutil.which("node")
    require(node and Path(node).is_absolute())
    with lab.store(with_runtime=True) as (ask, ids, _, runtime):
        root = runtime["root"]
        wrapper(root)
        site = root / "wordpress"
        target = root / "private"
        db = target / "merchant.sqlite"
        cfg = site / "wp-config.php"
        env = runtime["env"] | {
            "PATH": str(root) + ":" + runtime["env"]["PATH"],
            "LANG": "C.UTF-8",
        }

        def run(command, *args, reject=False):
            with cfg.open("x") as stream:
                stream.write(lab.CONFIG)
            try:
                p = subprocess.run(
                    [node, SCRIPT, command, target, *args],
                    cwd=root,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    timeout=40,
                    check=False,
                )
            finally:
                cfg.unlink()
            if reject:
                require(p.returncode != 0 and not p.stdout)
                return None
            if p.returncode:
                print(p.stderr.decode()[:220], flush=True)
            require(p.returncode == 0)
            [meta] = [
                json.loads(line)
                for line in p.stderr.splitlines()
                if line.startswith(b"{")
            ]
            return meta, json.loads(p.stdout) if p.stdout else None

        step0, initial = run(
            "start",
            site,
            "shop",
            "winter",
            "10=A0,11=A1,12=A2,13=A3,14=A4",
            "2",
            "2",
            "--approve",
        )
        require(initial is None and step0["step"] == 0)
        state, _ = run("status")
        require(state["products"] == 5 and state["step"] == 0 and not state["stopped"])
        print("registered", state["step"], state["products"], flush=True)
        run("poll", reject=True)
        ask("pwindow", items=lab.PRODUCTS, write=True)
        found = []
        for step, (cost, threshold) in enumerate(lab.STEPS[:3], 1):
            ask("terms", cost=cost, threshold=threshold)
            wait(state["validUntil"])
            run("current", reject=True)
            meta, packet = run("poll")
            require(meta == {"step": step, "changed": True})
            require(packet[:4] == ["meter-1", ["shop", "KR", "KRW", "winter"], 0, step])
            require(packet[5] - packet[4] == 2000 and packet[6] == 2)
            require(run("current") == ({"step": step}, packet))
            state, _ = run("status")
            stored = inspect(db)
            require(state["step"] == step == stored["state"]["step"])
            require(json.loads(stored["file"]) == packet)
            receipt = ask("rest", id=ids["A1"])
            row = next(row for row in packet[7] if row[0] == "A1")
            require(row[1] == "97000" and int(row[2]) == receipt["total"])
            require(not any(row[0] == "A4" for row in packet[7]))
            found.append(receipt["total"])
            print(
                "step",
                step,
                "cart",
                receipt["total"],
                "kept",
                state["kept"],
                flush=True,
            )
        require(found == [103000, 100000, 97000])
        ask("meter_probe", op="formula")
        wait(state["validUntil"])
        run("poll", reject=True)
        require(inspect(db) == stored)
        run("stop")
        stopped = inspect(db)
        require(
            stopped["stopped"]
            and stopped["file"] is None
            and run("status")[0]["stopped"]
        )
        for name in ("poll", "current"):
            run(name, reject=True)
        require(ask("orders")["count"] == 0)
        print("revoked, unsupported rate rejected without advancing, zero orders")


if __name__ == "__main__":
    main()

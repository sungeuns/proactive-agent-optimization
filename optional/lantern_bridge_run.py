import json
import select
import shutil
import time
from contextlib import contextmanager

from tools.lantern_bridge import need, plan

"""Replay in a disposable CLI PriceBuddy. No daemon, remote account, external HTTP or messages."""

import base64
import hashlib
import os
import subprocess
import tempfile
from pathlib import Path

from .woo import runtime

HOME = runtime.ROOT / "artifacts/bridge-lab"
SRC = HOME / "pricebuddy-1.1.7"
PHP = runtime.ROOT / "optional/lantern_bridge.php"
UPSTREAM = "1e6d56139b8ecd54895ed68655ad987a02c81980011b95ccd695b8ee9f5de1f3"


def command():
    base, exe, php = runtime.binaries()
    if (
        base == Path("/usr")
        or (SRC / ".env").exists()
        or not (SRC / "vendor/autoload.php").is_file()
        or hashlib.sha256((HOME / "pricebuddy.zip").read_bytes()).hexdigest()
        != UPSTREAM
    ):
        raise RuntimeError("Only the dedicated test installation is supported")
    for name in ("pdo", "pdo_mysql", "phar", "posix", "sockets"):
        php.extend(["-d", "extension=" + name])
    for name in ("bcmath", "sqlite3", "pdo_sqlite"):
        php.extend(["-d", f"extension={HOME}/extras/usr/lib/php/20250925/{name}.so"])
    return base, exe, php


DELAYS = (0, 600, 1200, 2100, 600, 2100, 0, 1200, 2100, 1200, 600, 0)
SCREEN = runtime.ROOT / "optional/lantern_bridge_screen.cjs"


def sources():
    return {
        p: hashlib.sha256((runtime.ROOT / p).read_bytes()).hexdigest()
        for p in (
            "tools/lantern_bridge.py",
            "optional/lantern_bridge_run.py",
            "optional/lantern_bridge.php",
            "optional/lantern_bridge_screen.cjs",
            "optional/woo/runtime.py",
            "research/lantern-bridge-plan.ko.md",
        )
    }


def now():
    return time.time_ns() // 1000000


def receive(proc):
    if not select.select([proc.stdout], [], [], 12)[0]:
        raise RuntimeError("Reader timeout")
    msg = proc.stdout.readline()
    if not msg.strip():
        raise RuntimeError("No receipt")
    return json.loads(msg)


def exchange(proc, data):
    proc.stdin.write(json.dumps(data).encode() + b"\n")
    proc.stdin.flush()
    return receive(proc)


@contextmanager
def service(cmd, env, location):
    proc = subprocess.Popen(
        cmd,
        env=env,
        cwd=location,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    try:
        yield proc
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(timeout=5)
        proc.stdout.close()
        if proc.returncode:
            raise RuntimeError("Reader exited")


def timetable():
    lines = [f"{i * 6000 + j},{i * 6000 + j + 3000}" for i, j in enumerate(DELAYS)]
    return plan("start_ms,end_ms\n" + "\n".join(lines))


def measure(app, screen):
    shop = receive(app)
    arms = shop["arms"]
    version = receive(screen)
    need(exchange(screen, {"init": arms}) is True)
    registration = [exchange(app, [k, 0, 0]) for k in arms]
    data = {"shop": shop, "browser": version, "initial": registration, "rounds": []}
    epoch = now() + 300
    data["epoch"] = epoch
    for i, event in enumerate(timetable()):
        start = epoch + event["start"]
        end = epoch + event["end"]
        times = {
            "cache": [event["observe"], event["restore"]],
            "open": [event["observe"]],
            "twice": [event["observe"], event["start"] + 1500],
            "timer": [6000 * i + 1000, 6000 * i + 4000],
            "edges": [event["observe"], event["restore"]],
        }
        shift = (i * 3) % len(arms)
        order = arms[shift:] + arms[:shift]
        schedule = sorted(
            [(epoch + t, k) for k in order for t in times[k.split("_")[1]]],
            key=lambda x: x[0],
        )
        logs = []
        for due, key in schedule:
            time.sleep(max(0, due - now()) / 1000)
            row = exchange(app, [key, start, end])
            if row["title"]:
                row["sent"] = exchange(
                    screen, {"key": key, "end": end, "title": row["title"]}
                )
            logs.append(row | {"due": due})
        data["rounds"].append(logs)
        print(
            i + 1,
            [r["key"] for r in logs if r["title"]],
            max(r["finish"] - r["due"] for r in logs),
            flush=True,
        )
    time.sleep(max(0, epoch + 72000 - now()) / 1000)
    data["screen"] = exchange(screen, {"stop": True})
    return data


def run():
    signature = sources()
    base, exe, php = command()
    with tempfile.TemporaryDirectory(prefix="ow-buddy-", dir="/tmp") as folder:
        dest = Path(folder)
        env = runtime.cli_env(dest, base)
        browser = {
            "HOME": os.environ["HOME"],
            "PATH": os.environ["PATH"],
            "LANG": "C.UTF-8",
            "NODE_PATH": os.environ["NODE_PATH"],
            "TMPDIR": folder,
        }
        with runtime.database(dest, base, exe, env) as secret:
            env.update(
                APP_ENV="testing",
                DB_CONNECTION="mariadb",
                DB_DATABASE="offerwatch",
                DB_USERNAME="observer",
                DB_PASSWORD=secret,
                DB_SOCKET=str(dest / "store.sock"),
                APP_URL="https://reader.invalid",
                APP_KEY="base64:" + base64.b64encode(os.urandom(32)).decode(),
                CACHE_STORE="array",
                SESSION_DRIVER="array",
                QUEUE_CONNECTION="sync",
                MAIL_MAILER="array",
                BROADCAST_CONNECTION="null",
                LOG_CHANNEL="stderr",
                BCRYPT_ROUNDS="4",
                APP_DEBUG="false",
            )
            subprocess.run(
                [*php, "artisan", "migrate", "--no-interaction"],
                env=env,
                cwd=SRC,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
                timeout=60,
            )
            with (
                service([*php, PHP], env, SRC) as app,
                service([shutil.which("node"), SCREEN], browser, dest) as screen,
            ):
                obs = measure(app, screen)
    need(sources() == signature)
    return {
        "writer": "bridge",
        "sources": signature,
        "upstream": UPSTREAM,
        "lock": hashlib.sha256((SRC / "composer.lock").read_bytes()).hexdigest(),
        **obs,
    }


if __name__ == "__main__":
    doc = run()
    with tempfile.NamedTemporaryFile(
        prefix="ow-bridge-", suffix=".json", delete=False
    ) as f:
        f.write(
            (
                json.dumps(
                    doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                )
                + "\n"
            ).encode()
        )
        print(f.name)

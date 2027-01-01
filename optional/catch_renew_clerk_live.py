"""Run WP-CLI in a disposable lab and send only supported samples into a fresh host."""

import json
import secrets
import socket
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_clerk as audit
from . import meter_probe as wp
from .woo import runtime

P = audit.pocket
need = audit.need
PHP = audit.ROOT / "tools/offerwatch_renew_clerk.php"
APP = audit.ROOT / "tools/offerwatch_renew_clerk.py"


@contextmanager
def store(folder):
    need(audit.digest(wp.PHAR.read_bytes()) == wp.CLI_PIN)
    database = runtime.database
    private = {}

    @contextmanager
    def share(dest, base, exe, env):
        with database(dest, base, exe, env) as secret:
            private.update(
                root=dest / "wordpress",
                env=env
                | {
                    "OW_DB_PASS": secret,
                    "OW_LAB": str(dest),
                    "OW_SALT": secrets.token_hex(48),
                    "WP_CLI_DISABLE_AUTO_CHECK_UPDATE": "1",
                },
            )
            yield secret

    src = (runtime.HERE / "bootstrap.php").read_text()
    tag = "if ($role==='discovery') {"
    need(src.count(tag) == 1)
    (folder / "bootstrap.php").write_text(
        src.replace(tag, "if ($role==='clerk') require __DIR__.'/clerk.php';\n" + tag)
    )
    for name, fp in [
        ("patch.php", runtime.HERE / "patch.php"),
        ("clerk.php", Path(__file__).with_name("catch_renew_clerk.php")),
    ]:
        (folder / name).write_text(fp.read_text())
    with (
        patch.object(runtime, "HERE", folder),
        patch.object(runtime, "database", share),
        runtime.store(bytecode=True) as ask,
    ):
        base, _, php = runtime.binaries()
        if base != Path("/usr"):
            php.extend(["-d", "extension=phar", "-d", "extension=posix"])
        cli = [
            *php,
            "-d",
            "allow_url_fopen=0",
            "-d",
            "memory_limit=512M",
            "-d",
            "display_errors=stderr",
            "-d",
            "sendmail_path=/bin/false",
            wp.PHAR,
            "--skip-packages",
            "--skip-themes",
            "--no-color",
        ]

        def call(*args):
            config = private["root"] / "wp-config.php"
            with config.open("x") as stream:
                stream.write(wp.CONFIG)
            try:
                return subprocess.run(
                    [*cli, *args],
                    cwd=private["root"],
                    env=private["env"],
                    capture_output=True,
                    check=False,
                    stdin=subprocess.DEVNULL,
                    timeout=30,
                )
            finally:
                config.unlink()

        yield ask, call


def host(action, path, raw=b""):
    return subprocess.run(
        [sys.executable, "-I", "-S", "-B", APP, action, path],
        input=raw,
        capture_output=True,
        check=False,
        timeout=8,
    )


def watch(ask, client, zone, history, rev):
    key, rows = P.parse(history)
    need(key == [*audit.PREFIX, zone] and len(rows) == rev)
    entry = rows[-1]
    clock = P.now()
    sync = None
    if rev == 1:
        sync = P.start(client, history, 100000, True)
    elif rev in (4, 7, 9, 12):
        sync = P.sync(client, history)
    guest = ask("clerk", op="guest", zip=zone)
    out = {
        "client_at": clock,
        "sync": None if not sync else sync["status"],
        "guest": guest,
    }
    if sync and sync["status"] == "ask":
        status, unit, fee, total = guest["cart"]
        need(status == 201 and total == unit + fee)
        confirmed = P.confirm(
            client,
            {
                "ticket": sync["ticket"],
                "scope": key,
                "revision": rev,
                "checked": guest["finish"],
                "unit": unit,
                "fee": fee,
                "available": True,
                "until": entry[-1],
            },
        )
        out["receipt"] = [confirmed, P.take(client), P.take(client)]
    return out


def trial(folder, smoke):
    with store(folder) as (ask, call):
        version = call("--version")
        need(version.returncode == 0)
        d = {
            "versions": ask("versions"),
            "cli": version.stdout.decode().strip(),
            "seed": ask("clerk", op="setup"),
            "frames": [],
            "csv": {},
            "rejections": [],
        }

        def seller(zone):
            return folder / (zone + ".sqlite")

        def client(zone):
            return folder / (zone + ".watch")

        for i, state in enumerate(audit.STEPS[:4] if smoke else audit.STEPS, 1):
            frame = {"edit": ask("clerk", op="change", state=state), "zones": []}
            for zone in audit.ZONES:
                before = P.now()
                wp_result = call("eval-file", PHP, *audit.PREFIX, zone)
                if wp_result.returncode or not wp_result.stdout:
                    raise RuntimeError(
                        f"WP sample failed at {i} {zone}, exit {wp_result.returncode}, refused={b'Clerk: hold' in wp_result.stderr}"
                    )
                proc = host(
                    "collect" if i > 1 else "init", seller(zone), wp_result.stdout
                )
                need(proc.returncode == 0)
                history = proc.stdout.decode()
                need(i == 1 or history.startswith(d["csv"][zone]))
                d["csv"][zone] = history
                result = watch(ask, client(zone), zone, history, i)
                result.update(
                    before=before,
                    sample=json.loads(wp_result.stdout),
                    bytes=len(proc.stdout),
                )
                frame["zones"].append(result)
            d["frames"].append(frame)
            print(
                "plate",
                i,
                [r["sync"] for r in frame["zones"]],
                file=sys.stderr,
                flush=True,
            )
        for zone in audit.ZONES:
            export = host("export", seller(zone))
            need(export.returncode == 0 and export.stdout.decode() == d["csv"][zone])
            P.revoke(client(zone))
        for name in audit.BAD[:1] if smoke else audit.BAD:
            ask("clerk", op="change", state=audit.STEPS[0], unsupported=name)
            scope = [*audit.PREFIX, "63122"]
            if name == "other_zone":
                scope[2] = "00001"
            if name == "other_sku":
                scope[1] = "CL-NONE"
            failed = call("eval-file", PHP, *scope)
            refused = b"Clerk: hold" in failed.stderr
            d["rejections"].append(
                [name, failed.returncode, len(failed.stdout), refused]
            )
            if name == "other_zone":
                stopped = host("collect", seller("63122"), failed.stdout)
                later = host("export", seller("63122"))
                d["stopped"] = [[x.returncode, len(x.stdout)] for x in (stopped, later)]
        d["end"] = ask("clerk", op="close")
        return d


if __name__ == "__main__":
    if (
        Path.cwd() != Path("/lab")
        or [k for _, k in socket.if_nameindex()] != ["lo"]
        or sys.argv[1:] not in (["--smoke"], ["--run"])
    ):
        raise SystemExit(1)
    with tempfile.TemporaryDirectory() as tmp:
        sys.stdout.buffer.write(
            audit.encode(trial(Path(tmp), sys.argv[1] == "--smoke"))
        )

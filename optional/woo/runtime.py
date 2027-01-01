"""Disposable CLI-only WordPress store. Never discovers a web installation or system DB."""

import hashlib
import json
import os
import pwd
import secrets
import shutil
import subprocess
import tempfile
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LAB = ROOT / "artifacts/woo"
PACKAGES = {
    "wordpress.zip": "1c2cc8b25bf47aedc0bf5efcdd3188280cadab326ef40f2f90f84940517889a7",
    "woocommerce.zip": "6070f03b539574e8f74e1fecbe46f310f8319bdc5b75e67f2c080c1f0834b478",
}


def unpack(dest):
    for name, digest in PACKAGES.items():
        path = LAB / name
        with path.open("rb") as f:
            if hashlib.sha256(f.read()).hexdigest() != digest:
                raise ValueError("Unexpected WordPress or WooCommerce archive")
            f.seek(0)
            with zipfile.ZipFile(f) as z:
                z.extractall(
                    dest
                    if name == "wordpress.zip"
                    else dest / "wordpress/wp-content/plugins"
                )


def binaries():
    local = LAB / "runtime/usr"
    base = local if local.is_dir() else Path("/usr")
    exe = base / "bin"
    if base == local:
        ext = base / "lib/php/20250925"
        php = [exe / "php8.5", "-n", "-d", f"extension_dir={ext}"]
        for module in (
            "ctype",
            "fileinfo",
            "iconv",
            "mbstring",
            "mysqlnd",
            "mysqli",
            "dom",
            "xml",
            "simplexml",
            "xmlreader",
            "xmlwriter",
            "gd",
            "exif",
            "curl",
            "zip",
            "intl",
            "tokenizer",
        ):
            php.extend(["-d", "extension=" + module])
    else:
        php = [shutil.which("php") or "php"]
    return base, exe, php


def cli_env(dest, base):
    env = {
        "HOME": str(dest),
        "PATH": f"{base}/bin:/usr/bin:/bin",
        "TMPDIR": str(dest),
        "LANG": "C.UTF-8",
        "TZ": "UTC",
        "MYSQL_HISTFILE": "/dev/null",
    }
    if base != Path("/usr"):
        env["LD_LIBRARY_PATH"] = str(base / "lib/x86_64-linux-gnu")
    return env


@contextmanager
def database(dest, base, exe, env):
    datadir = dest / "db"
    socket = dest / "store.sock"
    account = pwd.getpwuid(os.getuid()).pw_name
    common = ["--no-defaults", f"--basedir={base}", f"--datadir={datadir}"]
    settings = {"env": env, "cwd": dest, "stdout": subprocess.DEVNULL}
    subprocess.run(
        [
            exe / "mariadb-install-db",
            *common,
            "--skip-test-db",
            "--auth-root-authentication-method=socket",
            f"--auth-root-socket-user={account}",
        ],
        check=True,
        timeout=45,
        **settings,
    )
    host = [
        base / "sbin/mariadbd",
        *common,
        "--skip-networking",
        f"--socket={socket}",
        f"--pid-file={dest}/store.pid",
        "--innodb-buffer-pool-size=64M",
        "--max-connections=14",
        f"--log-error={dest}/db.log",
    ]
    proc = subprocess.Popen(host, stdin=subprocess.DEVNULL, **settings)
    try:
        client = [
            exe / "mariadb",
            "--no-defaults",
            "--protocol=socket",
            f"--socket={socket}",
            f"--user={account}",
        ]
        for _ in range(150):
            if proc.poll() is not None:
                print((dest / "db.log").read_text()[-1050:])
                raise RuntimeError("Private store database exited")
            if (
                socket.is_socket()
                and subprocess.run(
                    client,
                    input=b"SELECT 1;",
                    stderr=subprocess.DEVNULL,
                    timeout=3,
                    check=False,
                    **settings,
                ).returncode
                == 0
            ):
                break
            time.sleep(0.05)
        else:
            raise RuntimeError("Private store database not ready")
        secret = secrets.token_hex(24)
        statement = (
            "CREATE DATABASE offerwatch CHARACTER SET utf8mb4; "
            f"CREATE USER 'observer'@'localhost' IDENTIFIED BY '{secret}'; "
            "GRANT ALL ON offerwatch.* TO 'observer'@'localhost';"
        )
        subprocess.run(
            client, input=statement.encode(), timeout=10, check=True, **settings
        )
        yield secret
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


@contextmanager
def store(
    zone="Asia/Seoul",
    *,
    preflight=False,
    prices=False,
    bytecode=False,
    window=False,
    signpost=False,
    doorway=False,
    allowance=False,
):
    if os.getuid() == 0:
        raise RuntimeError("Use an ordinary user for this research lab")
    base, exe, php = binaries()
    with tempfile.TemporaryDirectory(prefix="ow-wc-", dir="/tmp") as tmp:
        dest = Path(tmp)
        if bytecode:
            cache = dest / "opcache"
            cache.mkdir(mode=0o700)
            php.extend(
                [
                    "-d",
                    "opcache.enable_cli=1",
                    "-d",
                    f"opcache.file_cache={cache}",
                    "-d",
                    "opcache.file_cache_only=1",
                ]
            )
        unpack(dest)
        if window:
            from tools.pack_woo import WINDOW_FILES, WINDOW_ZIP, _install

            _install(dest, WINDOW_ZIP, WINDOW_FILES)
        if preflight:
            from tools.pack_woo import install_in_lab

            install_in_lab(dest)
        if allowance:
            from tools import allowance_plugin, pack_woo

            pack_woo._install(dest, pack_woo.DELIVERY_ZIP, pack_woo.DELIVERY_FILES)
            pack_woo._install(dest, allowance_plugin.ZIP, allowance_plugin.FILES)
        if doorway:
            from tools import doorway_plugin

            doorway_plugin.pack._install(dest, doorway_plugin.ZIP, doorway_plugin.FILES)
        if signpost or doorway:
            from tools import signpost_plugin

            signpost_plugin.pack._install(
                dest, signpost_plugin.ZIP, signpost_plugin.FILES
            )
        if prices or signpost or doorway:
            from tools.pack_woo import install_prices_in_lab

            install_prices_in_lab(dest)
        env = cli_env(dest, base)
        with database(dest, base, exe, env) as secret:
            env = env | {
                "OW_DB_PASS": secret,
                "OW_LAB": tmp,
                "OW_SALT": secrets.token_hex(48),
            }

            def run(role, **data):
                args = [
                    *php,
                    "-d",
                    "memory_limit=512M",
                    "-d",
                    "max_execution_time=30",
                    "-d",
                    "display_errors=stderr",
                    "-d",
                    "sendmail_path=/bin/false",
                    "-d",
                    "allow_url_fopen=0",
                    "-d",
                    "date.timezone=UTC",
                    HERE / "bootstrap.php",
                    role,
                ]
                p = subprocess.run(
                    args,
                    input=json.dumps(data).encode(),
                    stdout=subprocess.PIPE,
                    cwd=dest,
                    env=env,
                    timeout=60,
                    check=False,
                )
                if p.returncode:
                    raise RuntimeError("Synthetic store failed at " + role)
                try:
                    return json.loads(p.stdout)
                except ValueError as exc:
                    raise RuntimeError("Missing store result for " + role) from exc

            run("install", zone=zone)
            run("activate")
            yield run


if __name__ == "__main__":
    with store() as request:
        print(request("versions"))

"""Disposable shop with one private UNIX socket. No live WordPress configuration is read."""

import json
import secrets
import subprocess
import tempfile
import time
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import lantern_tap as tap
from tools import lantern_tap_plugin as plugin

from . import lantern_peak_final as lab
from .lantern_peak_final import ROOT, base, need, wp

store = lab.lab.store
rt = store.base.woo.runtime
PHP = ROOT / "optional/lantern_tap.php"


class Shop:
    def __init__(self, directory, env, php, ask):
        self.root = directory
        self.site = directory / "wordpress"
        self.dir = directory / "private"
        self.dir.mkdir(mode=0o700)
        self.env = env
        self.php = php
        self.initial = ask("versions")
        self.activation = ask("tag", op="activate")
        self.until = int(time.time()) + 1800
        config = lab.settings("peaks", self.until, "")
        flag = "'history'=>'peaks',"
        need(config.count(flag) == 1)
        config = config.replace(
            flag,
            "'tap'=>true,'socket_dir'=>getenv('OW_LAB').'/private',"
            + " 'history'=>getenv('OW_PLAIN')?'off':'peaks',",
        )
        with (self.site / "wp-config.php").open("x") as out:
            out.write(config)

    def run(self, *args, body=None, guest=False, plain=False):
        result = subprocess.run(
            [*self.php, *args],
            input=tap.encode(body) if body is not None else b"",
            env=self.env | ({"OW_PLAIN": "1"} if plain else {}),
            cwd=self.site if guest else self.root,
            capture_output=True,
            timeout=16,
            check=False,
        )
        if result.returncode or result.stderr:
            raise ValueError("local php failed", result.returncode, result.stderr[:450])
        return result.stdout

    def page(self, plain=True):
        return self.run("-r", lab.GUEST, guest=True, plain=plain).decode()

    def apply(self, *values):
        return json.loads(self.run(PHP, body=values))

    def cart(self):
        return self.apply("cart")

    def read(self):
        return tap.collect([*self.php, wp.PHAR], self.site, self.env, 10)


@contextmanager
def isolated():
    need(base.digest(wp.PHAR.read_bytes()) == wp.CLI_PIN)
    original = rt.database
    local = {}

    @contextmanager
    def inside(dest, usr, exe, env):
        with original(dest, usr, exe, env) as pwd:
            local.update(
                directory=dest,
                env=env
                | {
                    "OW_DB_PASS": pwd,
                    "OW_LAB": str(dest),
                    "OW_SALT": secrets.token_hex(48),
                    "WP_CLI_DISABLE_AUTO_CHECK_UPDATE": "1",
                },
            )
            yield pwd

    with (
        patch.object(rt, "database", inside),
        patch.object(store, "plugin", plugin),
        store.install() as ask,
        tempfile.TemporaryDirectory() as cache,
    ):
        usr, _, php = rt.binaries()
        if usr != Path("/usr"):
            php.extend(["-d", "extension=phar", "-d", "extension=posix"])
        for flag in (
            "opcache.enable_cli=1",
            "opcache.file_cache_only=1",
            "opcache.optimization_level=0",
            f"opcache.file_cache={cache}",
            "memory_limit=512M",
            "display_errors=stderr",
            "sendmail_path=/bin/false",
            "allow_url_fopen=0",
            "max_execution_time=12",
        ):
            php.extend(["-d", flag])
        yield Shop(**local, php=php, ask=ask)


if __name__ == "__main__":
    with isolated() as site:
        print(site.initial, site.activation, flush=True)
        print(site.apply(95000, 7000, 200000, "auto"), flush=True)
        with closing(tap.events(site.dir, site.read, 4)) as gen:
            print(next(gen), flush=True)
            for change in [
                (95000, 5000, 200000, "auto"),
                (95000, 5000, 200000, "resave"),
                (96000, 6000, 200000, "auto"),
                (94000, 5000, 200000, "expires"),
            ]:
                print(site.apply(*change), flush=True)
                print(next(gen), flush=True)
                print(site.page()[-170:], site.cart()["after"]["totals"], flush=True)
            print(next(gen), flush=True)
            print(next(gen), flush=True)
        print(site.apply("orders"))

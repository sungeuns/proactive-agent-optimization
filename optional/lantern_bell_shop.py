"""Install the Tag 0.2.0 ZIP before activating WooCommerce in a test shop."""

import tempfile
from contextlib import contextmanager
from unittest.mock import patch

from tools import lantern_bell_plugin as plugin

from . import lantern_tag_rates as rates
from . import lantern_tag_shop as shop
from .lantern_rollcall_run import ALL, ROUTE, base, now

ROLE = (
    """
if ($role==='bell') {require __DIR__.'/../lantern_bell.php';exit(1);}
"""
    + rates.ROUTE
    + shop.ROUTE
)
PRICES = {s: 100000 if s == "LOC01" else 111000 for s in ALL}


@contextmanager
def install():
    rt = base.woo.runtime
    original = rt.unpack

    def load(dest):
        original(dest)
        plugin.install(dest)

    with (
        patch.object(rt, "unpack", load),
        patch.object(base.woo, "ROLE", ROLE + base.woo.ROLE),
    ):
        yield


if __name__ == "__main__":
    rt = base.woo.runtime
    previous = rt.database

    @contextmanager
    def disk(dest, location, exe, env):
        with tempfile.TemporaryDirectory(dir=base.ROOT / "artifacts") as d:
            (dest / "db").symlink_to(d, target_is_directory=True)
            with previous(dest, location, exe, dict(env, TMPDIR=d)) as pwd:
                yield pwd

    with (
        patch.object(rt, "database", disk),
        install(),
        patch.object(base.woo, "ROLE", ROUTE + base.woo.ROLE),
        patch.object(base.woo, "PRICES", PRICES),
        base.woo.shop() as (ask, ids, _),
    ):
        print(ask("tag", op="activate"))
        tag = None
        for n in (0, 1, 1, 5, 3, 0):
            print(ask("bell", op="move", n=n))
            d = ask("bell", op="snapshot", until=now() // 1000 + 1800, etag=tag)
            tag = d["list"]["tag"]
            d["list"]["raw"] = d["list"]["raw"][:128]
            print(d)
        for s in ("cookie", "logged", "off", "oversize", "wrong", "extra", "auth"):
            d = ask(
                "bell", op="snapshot", until=now() // 1000 + 1800, etag=None, test=s
            )
            print(s, d["list"]["code"], d["list"]["raw"][:65])

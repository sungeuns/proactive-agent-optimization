"""Check opt-in history emission in a new, local shop."""

import tempfile
from contextlib import contextmanager
from unittest.mock import patch

from tools import lantern_peak_plugin as plugin

from . import lantern_rollcall_run as shared
from . import lantern_tag_rates as rates
from . import lantern_tag_shop as tag
from .lantern_bell_run import base, now

ROLE = (
    """
if ($role==='peak') {require __DIR__.'/../lantern_peak.php';exit(1);}
"""
    + tag.ROUTE
    + rates.ROUTE
    + shared.ROUTE
)


@contextmanager
def install():
    rt = base.woo.runtime
    original = rt.unpack
    database = rt.database

    def load(dest):
        original(dest)
        plugin.install(dest)

    @contextmanager
    def disk(dest, location, exe, env):
        with tempfile.TemporaryDirectory(dir=base.ROOT / "artifacts") as d:
            (dest / "db").symlink_to(d, target_is_directory=True)
            with database(dest, location, exe, dict(env, TMPDIR=d)) as pwd:
                yield pwd

    with (
        patch.object(rt, "unpack", load),
        patch.object(rt, "database", disk),
        patch.object(base.woo, "ROLE", ROLE + base.woo.ROLE),
        patch.object(base.woo, "PRICES", dict.fromkeys(shared.ALL, 111000)),
        base.woo.shop() as (ask, ids, _),
    ):
        if ids["LOC01"] != 10:
            raise ValueError("Wrong catalog")
        yield ask


if __name__ == "__main__":
    with install() as ask:
        print(ask("tag", op="activate"), flush=True)
        end = now() // 1000 + 3600
        for i, f in enumerate([10000, 5000, 5001, 4000, 3000, 5000]):
            print(ask("peak", op="apply", unit=95000, fee=f))
            print(ask("peak", op="publish", prev=i, mode="peaks", until=end))
            print(ask("tag_rates", mode="standard", id=10)["after"]["totals"])
            for mode in ("plain", "current", "two", "peaks"):
                rec = ask("peak", op="read", mode=mode, until=end)
                print(
                    rec["path"], mode, rec["html"].split("</p>")[-1][:260], flush=True
                )

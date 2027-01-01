"""Render the unmodified WordPress template loader in a throwaway shop."""

import re
import tempfile
from contextlib import contextmanager
from unittest.mock import patch

from tools import lantern_tag_plugin as plugin

from . import lantern_terms_run as old
from .lantern_rollcall_run import base, now

ROUTE = """
if ($role==='tag') {require __DIR__.'/../lantern_tag.php';exit(1);}
"""
PRICES = old.PRICES | {"LOC25": 100000, "LOC26": 100000}
NOTE = re.compile(
    r'<p class="ow-delivery">[^<]+<span class="ow-shipping" data-krw="[0-9]+" data-sku="LOC[0-9]{2}">[^<]+</span></p>'
)


@contextmanager
def install():
    rt = base.woo.runtime
    unpack = rt.unpack

    def load(dest):
        unpack(dest)
        plugin.pack._install(dest, plugin.ZIP, plugin.FILES)

    with (
        patch.object(rt, "unpack", load),
        patch.object(base.woo, "ROLE", ROUTE + base.woo.ROLE),
    ):
        yield


if __name__ == "__main__":
    rt = base.woo.runtime
    previous = rt.database

    @contextmanager
    def disk(dest, location, exe, env):
        with tempfile.TemporaryDirectory(dir=base.ROOT / "artifacts") as d:
            (dest / "db").symlink_to(d, target_is_directory=True)
            with previous(dest, location, exe, dict(env, TMPDIR=d)) as p:
                yield p

    with (
        patch.object(rt, "database", disk),
        install(),
        patch.object(base.woo, "ROLE", old.shared.ROUTE + base.woo.ROLE),
        patch.object(base.woo, "PRICES", PRICES),
        base.woo.shop() as (ask, ids, _),
    ):
        print(ask("tag", op="activate"))
        for card in (False, True):
            d = ask("tag", op="page", id=10, until=now() // 1000 + 3600, card=card)
            h = d.pop("html")
            print(d, len(h.encode()), NOTE.findall(h), h[:75])
            print(
                [
                    key
                    for key in re.findall(
                        r'<script type="application/ld\+json".*?</script>', h
                    )
                ][:1].__str__()[:650]
            )
            for match in list(re.finditer("product-price|ow-shipping", h))[-4:]:
                print(h[match.start() - 30 : match.start() + 95])

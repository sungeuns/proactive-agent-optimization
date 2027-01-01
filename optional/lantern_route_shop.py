"""Synthetic WooCommerce lab with four shipping zones and an independent store process."""

import json
import subprocess
from contextlib import contextmanager
from unittest.mock import patch

from tools import lantern_route_plugin as plugin

from . import lantern_tap_shop as shop
from .lantern_tap_shop import ROOT, need, wp

SAMPLES = ("04524", "63119", "63120", "63122", "63125", "63126", "63999", "64000")
CAPS = (*range(96000, 106000, 1000), 99999, 100001)


def frame(
    unit=95000,
    base=7000,
    prefix=9000,
    span=8000,
    single=6000,
    code="63122",
    p=30,
    r=20,
    e=10,
    b=40,
    free=200000,
    spanfree=200000,
    pattern="63120...63125",
):
    return [
        unit,
        [b, [], base, free],
        [p, ["63*"], prefix, 200000],
        [r, [pattern], span, spanfree],
        [e, [code], single, 200000],
    ]


SCHEDULE = (
    frame(),
    frame(single=5000),
    frame(single=5000, code="04524"),
    frame(single=5000),
    frame(single=5000, e=25),
    frame(single=5000, e=25, span=5000),
    frame(single=5000, e=25, span=5000, p=5),
    frame(single=5000, e=25, span=5000, p=5, prefix=4000),
    frame(single=5000, e=25, span=5000, p=5, prefix=4000, r=1),
    frame(b=0),
    frame(b=0, base=5000),
    frame(b=0, base=5001),
    frame(b=0, base=4000),
    frame(base=4000),
    frame(base=4000, single=5000, span=3000, prefix=5000),
    frame(free=95000, spanfree=95000),
    frame(unit=94999, free=95000, spanfree=95000),
    frame(unit=95000, free=95000, spanfree=95000),
    frame(),
    frame(single=5000, base=5000, span=5000, prefix=5000),
    frame(single=5000, base=5000, span=5000, prefix=5000, code="04524"),
    frame(),
    frame(span=4000, pattern="63119...63126", single=5000),
    frame(span=4000, pattern="63120...63125", single=5000, code="04524"),
    frame(),
)


@contextmanager
def isolated():
    original = shop.lab.settings

    def settings(*args):
        return original(*args).replace("'items'=>[10=>", "'route'=>true,'items'=>[10=>")

    with (
        patch.object(shop, "plugin", plugin),
        patch.object(shop.lab, "settings", settings),
        shop.isolated() as site,
    ):
        need("'route'=>true" in (site.site / "wp-config.php").read_text())
        yield site


def edit(site, config):
    return json.loads(site.run(ROOT / "optional/lantern_route.php", body=config))


def probe(site, sample=None):
    file = "lantern_route_cart.php" if sample else "lantern_route.php"
    more = [sample] if sample else []
    r = subprocess.run(
        [
            *site.php,
            wp.PHAR,
            "--skip-packages",
            "--no-color",
            "eval-file",
            ROOT / "tools" / file,
            "10",
            "LOC01",
            *more,
        ],
        cwd=site.site,
        env=site.env,
        timeout=20,
        capture_output=True,
        check=False,
    )
    need(not r.returncode and not r.stderr)
    return json.loads(r.stdout)


if __name__ == "__main__":
    with isolated() as site:
        for i in (0, 1, 2, 9, 15):
            print(i, edit(site, SCHEDULE[i]), flush=True)
            print(probe(site)["zones"], flush=True)
            for sample in ("00000", "04524", "63122"):
                d = probe(site, sample)
                print(d["zone"], sample, d["cart"]["totals"]["total_price"], flush=True)

"""Follow dated HTML through the unmodified PriceBuddy scraper and notification DB."""

import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
from contextlib import contextmanager, nullcontext
from itertools import product
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from . import lantern_bridge_run as lab
from . import lantern_forecast_compat as parser
from .lantern_bridge_trial import encode, exact, need

ROOT = parser.ROOT
PHP = ROOT / "optional/lantern_forecast_alarm.php"
PLAN = ROOT / "research/lantern-forecast-alarm-plan.ko.md"
REPORT = ROOT / "results/measured/lantern-forecast-alarm.json"
PIN = "0b9d4ba42d13aa71458f21f334b3d0adfef54470102a98320c134cd52605cd67"
NAMES = (
    "current",
    "time",
    "hint",
    "offer_current",
    "offer_sale",
    "offer_regular",
    "announce_only",
    "css",
)
TICKS = (-10, -1, 0, 59, 60, 90, 120, 180)


def sources():
    return (
        lab.sources()
        | parser.sources()
        | {
            str(p.relative_to(ROOT)): parser.digest(
                p.read_bytes().replace(PIN.encode(), b"PENDING")
                if p.suffix == ".py"
                else p.read_bytes()
            )
            for p in (Path(__file__).resolve(), PHP, PLAN)
        }
    )


def cases():
    return [list(row) for row in product(NAMES, (9000, 9500, 9501), (False, True))]


def render(name, value, tick):
    if tick in (-10, 90, 120, 180):
        price = value if tick == 120 else 10000
        node = {
            "@context": "https://schema.org",
            "@type": "Product",
            "name": "Tea",
            "sku": "TEA",
            "offers": {
                "@type": "Offer",
                "price": price,
                "priceCurrency": "KRW",
                "availability": "https://schema.org/InStock",
            },
        }
        return (
            '<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<script type="application/ld+json">'
            + parser.serialize(node).decode().strip()
            + '</script></head><body><h1>Tea</h1><p id="live">Now '
            + f'<span class="price">{price}</span> <span class="currency">KRW</span> '
            + '<span class="stock">InStock</span></p></body></html>'
        )
    if name == "announce_only":
        name = "offer_sale" if tick == -1 else "current"
    if name == "css":
        name = "offer_sale"
    return parser.render([value, "InStock", 0, "number", tick])[name]


def inputs():
    return [
        [
            "css" if name == "css" else "schema",
            [[t, render(name, value, t)] for t in TICKS if t != 90 or extra],
        ]
        for name, value, extra in cases()
    ]


def check_source(root):
    with ZipFile(lab.HOME / "pricebuddy.zip") as archive:
        names = [f for f in archive.namelist() if not f.endswith("/")]
        need(len(names) == 1048)
        for name in names:
            need((root / name.partition("/")[2]).read_bytes() == archive.read(name))


def measure():
    lab.command()
    signature = sources()
    data = b"".join(encode(entry) for entry in inputs())
    database = lab.runtime.database

    @contextmanager
    def disk_db(dest, base, exe, env):
        with tempfile.TemporaryDirectory(
            dir=ROOT / "artifacts", prefix="alarm-db-"
        ) as d:
            (dest / "db").symlink_to(d, target_is_directory=True)
            with database(dest, base, exe, env) as password:
                yield password

    def reader(cmd, env, location):
        if cmd[-1] != lab.PHP:
            return nullcontext(None)
        return nullcontext((cmd[:-1] + [PHP], env, location))

    def acquire(job, _screen):
        cmd, env, location = job
        run = subprocess.run(
            cmd,
            input=data,
            env=env,
            cwd=location,
            capture_output=True,
            timeout=90,
            check=True,
        )
        need(not run.stderr)
        return json.loads(run.stdout)

    with tempfile.TemporaryDirectory(dir=ROOT / "artifacts", prefix="alarm-site-") as d:
        path = Path(d) / lab.SRC.name
        shutil.copytree(lab.SRC, path)
        check_source(path)
        with (
            patch.dict(os.environ, {"NODE_PATH": ""}),
            patch.object(lab, "SRC", path),
            patch.object(lab.runtime, "database", disk_db),
            patch.object(lab, "service", reader),
            patch.object(lab, "measure", acquire),
        ):
            doc = lab.run()
        check_source(path)
    need(signature == sources())
    return dict(doc, writer="forecast-alarm", sources=signature, cases=cases())


def expected(name, price, t):
    if t in (-10, 90, 180):
        return 10000
    if t == 120 or name == "offer_sale" or (name == "announce_only" and t == -1):
        return price
    if name == "offer_regular":
        return 10000
    return price if 0 <= t < 60 else 10000


def check(doc):
    exact(
        sorted(doc),
        sorted(
            [
                "writer",
                "upstream",
                "lock",
                "sources",
                "rows",
                "mock",
                "versions",
                "cases",
            ]
        ),
    )
    exact(doc["upstream"], lab.UPSTREAM)
    exact(
        doc["lock"], "545e0b471901f5f6838fd885e798b54ea930967340a2ae56775d269ef8be4a59"
    )
    exact(doc["versions"], ["8.5.4", "13.47.0"])
    exact(doc["writer"], "forecast-alarm")
    exact(doc["sources"], sources())
    exact(doc["cases"], cases())
    report = {}
    reads = 0
    for (name, price, extra), (_, pages), rows in zip(
        cases(), inputs(), doc["rows"], strict=True
    ):
        score = report.setdefault(
            name, {"early": 0, "active": 0, "ended": 0, "next": 0, "over": 0}
        )
        count = 0
        prior = 10000
        for (tick, page), entry in zip(pages, rows, strict=True):
            reads += 1
            visible = int(re.search(r'class="price">([0-9]+)<', page)[1])
            exact(visible, price if tick in (0, 59, 120) else 10000)
            value = expected(name, price, tick)
            sent = value != prior and value <= 9500
            count += int(sent)
            prior = value
            exact(
                entry,
                [
                    tick,
                    [parser.digest(page.encode())],
                    value,
                    sent,
                    count,
                    tick if sent else None,
                    f"Price drop: Tea (₩{price:,})" if sent else None,
                ],
            )
            if entry[3]:
                tag = (
                    "over"
                    if price > 9500
                    else "early"
                    if tick < 0
                    else "active"
                    if tick < 60
                    else "ended"
                    if tick < 120
                    else "next"
                )
                score[tag] += 1
    exact(reads, 360)
    exact(doc["mock"], reads)
    return report


def load():
    raw = REPORT.read_bytes()
    need(parser.digest(raw) == PIN)
    doc = json.loads(raw)
    need(raw == encode(doc))
    return doc


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--live", action="store_true")
    opts = cli.parse_args()
    doc = measure() if opts.live else load()
    print(check(doc))
    need(parser.digest(encode(doc)) == PIN)

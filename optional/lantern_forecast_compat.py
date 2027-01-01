"""Probe PriceBuddy's native price and availability selectors with dated offers."""

import argparse
import json
import subprocess
import zipfile
from datetime import datetime, timedelta, timezone
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from .lantern_bridge_variant import (
    APP,
    ARCHIVE,
    REV,
    ROOT,
    STATUS,
    digest,
    require,
    serialize,
)

REPORT = ROOT / "results/measured/lantern-forecast-compat.json"
PLAN = ROOT / "research/lantern-forecast-compat-plan.ko.md"
PHP = Path(__file__).with_suffix(".php")
PIN = "c7c26d6beba8568abdedf4538aee1323c454a7459f4a512fe9295b301419172c"
FILES = (
    "composer.lock",
    "app/Dto/AvailabilityMatchDto.php",
    "app/Dto/AvailabilityStrategyDto.php",
    "app/Dto/StandardStrategyDto.php",
    "app/Enums/ScraperStrategyType.php",
    "app/Enums/StockStatus.php",
    "app/Services/SchemaOrgService.php",
    "app/Services/ScrapeUrl.php",
    "app/Services/StrategyExtractor.php",
)
START = datetime(2026, 12, 28, tzinfo=timezone.utc)
LIMIT = 9500
REGULAR = 10000
STEPS = (-1, 0, 59, 60)
SCHEMA = "https://schema.org"
NAMES = (
    "current",
    "time",
    "hint",
    "offer_regular",
    "offer_sale",
    "offer_current",
    "scripts_regular",
    "scripts_sale",
    "graph_regular",
    "graph_sale",
    "aggregate",
    "no_stock",
)


def sources():
    files = [
        PHP,
        PLAN,
        Path(__file__).resolve(),
        PHP.with_name("lantern_bridge_variant.py"),
    ]
    return {
        str(p.relative_to(ROOT)): digest(
            p.read_bytes().replace(PIN.encode(), b"PENDING")
            if p.name == "lantern_forecast_compat.py"
            else p.read_bytes()
        )
        for p in files
    }


def upstream():
    archive = APP.parent / "pricebuddy.zip"
    require(digest(archive.read_bytes()) == ARCHIVE, "Unexpected archive")
    result = {}
    with zipfile.ZipFile(archive) as z:
        for name in FILES:
            data = z.read(APP.name + "/" + name)
            require((APP / name).read_bytes() == data, "Modified PriceBuddy source")
            result[name] = digest(data)
    for name in ("WebScraperFake.php", "AbstractWebScraper.php"):
        vendor = "vendor/jez500/web-scraper-for-laravel/src/" + name
        result[vendor] = digest((APP / vendor).read_bytes())
    return result


def scenarios():
    return [
        list(x)
        for x in product(
            (9000, 9500, 9501), STATUS, (0, 9), ("number", "string"), STEPS
        )
    ]


def instant(sec, zone):
    stamp = START + timedelta(seconds=sec)
    return (
        stamp.astimezone(timezone(timedelta(hours=zone)))
        .isoformat()
        .replace("+00:00", "Z")
    )


def render(row):
    amount, stock, zone, encoding, moment = row
    current = 0 <= moment < 60
    price, status = (amount, stock) if current else (REGULAR, "InStock")
    first, last = instant(0, zone), instant(60, zone)

    def quoted(n):
        return str(n) if encoding == "string" else n

    def offer(value, inventory, opening, closing):
        return {
            "@type": "Offer",
            "price": quoted(value),
            "priceCurrency": "KRW",
            "availability": SCHEMA + "/" + inventory,
            "validFrom": instant(opening, zone),
            "validThrough": instant(closing, zone),
        }

    def typed(offers):
        return {"@type": "Product", "name": "Tea", "sku": "TEA", "offers": offers}

    def page(*blocks, clock=False, hint=False):
        head = '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        for block in blocks:
            snippet = serialize({"@context": SCHEMA, **block}).decode().strip()
            require("<" not in snippet, "Unexpected script content")
            head += '<script type="application/ld+json">' + snippet + "</script>"
        if hint:
            times = (
                serialize({"sku": "TEA", "start": first, "end": last}).decode().strip()
            )
            head += (
                '<script type="application/json" id="schedule">' + times + "</script>"
            )
        body = (
            '<body><h1>Tea</h1><p id="live">Now '
            f'<span class="price">{price}</span> <span class="currency">KRW</span> '
            f'<span class="stock">{status}</span></p>'
            f"<p>Sale {amount} KRW {stock} from "
        )

        def show(t):
            return f'<time datetime="{t}">{t}</time>' if clock else t

        return (
            head
            + "</head>"
            + body
            + show(first)
            + " until "
            + show(last)
            + " (end excluded)</p></body></html>"
        )

    sale = offer(amount, stock, 0, 60)
    regular = offer(REGULAR, "InStock", *((60, 3600) if moment >= 60 else (-3600, 0)))
    now = sale if current else regular
    return {
        "current": page(typed(now)),
        "time": page(typed(now), clock=True),
        "hint": page(typed(now), hint=True),
        "offer_regular": page(typed([regular, sale])),
        "offer_sale": page(typed([sale, regular])),
        "offer_current": page(typed([now, regular if current else sale])),
        "scripts_regular": page(typed(regular), typed(sale)),
        "scripts_sale": page(typed(sale), typed(regular)),
        "graph_regular": page({"@graph": [typed(regular), typed(sale)]}),
        "graph_sale": page({"@graph": [typed(sale), typed(regular)]}),
        "aggregate": page(
            typed(
                {
                    "@type": "AggregateOffer",
                    "lowPrice": quoted(amount),
                    "highPrice": quoted(REGULAR),
                    "priceCurrency": "KRW",
                    "offerCount": 2,
                    "offers": [regular, sale],
                }
            )
        ),
        "no_stock": page(typed({k: v for k, v in now.items() if k != "availability"})),
    }


def request():
    return b"".join(
        serialize([instant(row[-1], 0), render(row)]) for row in scenarios()
    )


def measure():
    from .woo import runtime

    files = upstream()
    pages = request()
    base, _, cmd = runtime.binaries()
    with TemporaryDirectory() as folder:
        env = runtime.cli_env(Path(folder), base)
        run = subprocess.run(
            [*cmd, "-d", "allow_url_fopen=0", "-d", "display_errors=stderr", PHP],
            cwd=folder,
            env=env,
            input=pages,
            capture_output=True,
            check=True,
            timeout=60,
        )
        require(not run.stderr, "PHP: " + run.stderr.decode()[:300])
    require(files == upstream(), "Source drift")
    doc = {
        "revision": REV,
        "upstream": files,
        "sources": sources(),
        "cases": scenarios(),
        "input_sha256": digest(pages),
        **json.loads(run.stdout),
    }
    doc["summary"] = evaluate(doc)
    return doc


def reference(case, mode, reader):
    price, inventory, _, _, tick = case
    sale = tick in (0, 59)
    implicit = False
    if reader == "schema":
        if mode.endswith("_regular"):
            sale = False
        if mode.endswith("_sale") or mode == "aggregate":
            sale = True
        implicit = mode in ("aggregate", "no_stock")
    value, state = (price, inventory) if sale else (REGULAR, "InStock")
    raw = state if reader == "css" else SCHEMA + "/" + state
    return [
        str(value),
        "KRW",
        None if implicit else raw,
        "in_stock" if implicit else STATUS[state],
    ]


def score(case, observation):
    value, currency, raw, result = observation
    amount, inventory, _, _, tick = case
    active = 0 <= tick < 60
    expected = amount if active else REGULAR
    wanted = STATUS[inventory] if active else "in_stock"
    target = wanted == "in_stock" and expected <= LIMIT
    selected = currency == "KRW" and int(value) <= LIMIT and result == "in_stock"
    correct = target and selected and int(value) == expected
    wrong = selected and not correct
    return {
        "match": currency == "KRW" and int(value) == expected and result == wanted,
        "missing_stock": raw is None,
        "eligible": target,
        "correct": correct,
        "missed": target and not correct,
        "early": wrong and tick < 0,
        "late": wrong and tick >= 60,
        "blocked": wrong and active,
    }


def evaluate(doc):
    def counts(rows):
        counts = {key: sum(int(item[key]) for item in rows) for key in rows[0]}
        counts["eligible_series"] = 0
        counts["clean_series"] = 0
        for start in range(0, len(rows), 4):
            before, first, last, after = rows[start : start + 4]
            if first["eligible"]:
                counts["eligible_series"] += 1
                if (
                    first["correct"]
                    and last["correct"]
                    and not before["early"]
                    and not after["late"]
                ):
                    counts["clean_series"] += 1
        return counts

    summary = {}
    for reader in ("schema", "css"):
        summary[reader] = {}
        for name in NAMES:
            summary[reader][name] = counts(
                [
                    score(case, values[name][reader])
                    for case, (_, values) in zip(
                        doc["cases"], doc["observations"], strict=True
                    )
                ]
            )
    return summary


def verify(doc):
    require(doc["revision"] == REV, "Revision")
    require(doc["sources"] == sources(), "Source mismatch")
    require(doc["input_sha256"] == digest(request()), "HTML mismatch")
    cases = scenarios()
    require(serialize(cases) == serialize(doc["cases"]), "Unexpected cases")
    for case, (clock, values) in zip(cases, doc["observations"], strict=True):
        require(clock == int(START.timestamp()) + case[-1], "Wrong timestamp")
        require(set(values) == set(NAMES), "Missing placement")
        for mode, result in values.items():
            require(set(result) == {"schema", "css"}, "Reader mismatch")
            for reader, observed in result.items():
                expected = reference(case, mode, reader)
                require(
                    observed == expected,
                    f"Unexpected observation {case} {mode} {reader}: {observed} vs {expected}",
                )
    require(serialize(evaluate(doc)) == serialize(doc["summary"]), "Score mismatch")
    require(digest(serialize(doc)) == PIN, "Evidence has changed")


def load():
    raw = REPORT.read_bytes()
    require(digest(raw) == PIN, "Evidence hash mismatch")
    doc = json.loads(raw)
    verify(doc)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live", action="store_true", help="Repeat in the local PHP lab"
    )
    parser.add_argument("--example", choices=NAMES, help="Print a page 1s before start")
    args = parser.parse_args()
    if args.example:
        print(render(scenarios()[0])[args.example])
    else:
        result = measure() if args.live else load()
        if args.live:
            verify(result)
        print(
            len(result["cases"]),
            "conditions",
            len(NAMES),
            "templates",
            result["versions"],
        )
        for name in NAMES:
            print(name, result["summary"]["schema"][name])
        print("css current", result["summary"]["css"]["current"])

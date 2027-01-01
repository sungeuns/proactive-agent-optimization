"""Opt-in temporary store. Signed-off CSV, Store API, native HTML and fresh cart."""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import offerwatch_catch_scout as scout
from tools import offerwatch_catch_source as source
from tools import offerwatch_catch_wake as wake

from . import catch_follow_shop_run as lab
from . import catch_wake_share as share
from . import lantern_latch_pulse_woo_lab as woo
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

trial = lab.trial
base, shop, old, rec = trial.base, trial.shop, trial.old, trial.rec
SKU, PEER = base.SKUS
SERIES = "Coast"
CAP = 100000
PHP = Path(__file__).with_name("catch_source_shop.php")
FILE = ROOT / "results/measured/catch-source-shop.json"
PLAN = ROOT / "research/catch-source-shop-plan.ko.md"
PLAN_SHA = "e1a16af921ccd4bfb1610f89fb19165f60b67f9f9764426f52f395ad33ffb992"
PUBLISHER = "a3ddcf4dbd262b15476a9787e4d63e42382cadf6cbca7b8dae4a4601fa5c3ed9"
H, L, B = (116000, 4000), (95000, 4000), (96000, 4000)
R = ("regular", 4000)
DIRECT = (H, H, L)
CASES = {
    "direct": DIRECT,
    "regular": (R, R, L),
    "hidden": (L, H, L),
    "boundary": (L, (97000, 4000), B),
    "fee_only": (L, ("keep", 6000), ("keep", 4000)),
    "free": ((98000, 4000), ("keep", 4000), ("keep", "free")),
    "false_unit": (H, H, (98000, 4000)),
    "equal": (L, B, L),
    "short": (H, L, H),
    "lasting": (H, L, L),
    "rebound": (H, L, B),
    "fee_rise": (H, H, (95000, 6000)),
    "shipping": DIRECT,
    "withdrawn": DIRECT,
    "late": DIRECT,
    "clock_gap": DIRECT,
}


def sources():
    need(
        digest(PLAN.read_bytes()) == PLAN_SHA
        and digest(Path(source.__file__).read_bytes()) == PUBLISHER
    )
    return {
        "plan": PLAN_SHA,
        "runner": digest(Path(__file__).read_bytes()),
        "manager": digest(PHP.read_bytes()),
        "export": digest(woo.PHP.read_bytes()),
        "wake_app": digest(share.app()),
        "fixture": digest(canonical(lab.sources())),
        **{
            m.__name__: digest(Path(m.__file__).read_bytes())
            for m in (
                woo,
                source,
                source.feed,
                scout,
                wake,
                wake.source,
                wake.wire,
                wake.device,
                wake.ring,
                wake.device.gate,
            )
        },
    }


def php(site, *args):
    woo._check(site)
    return json.loads(
        site.run(
            woo.wp.PHAR,
            "--skip-packages",
            "--no-color",
            "eval-file",
            PHP,
            *map(str, args),
            guest=True,
        )
    )


def scripts(site):
    raw = shop.php()
    for old_text, replacement in (
        (
            b"$rate['method_id'] === 'flat_rate'",
            b"$rate['method_id'] === 'free_shipping'",
        ),
        (b"$rate['price'] === '4000'", b"$rate['price'] === '0'"),
    ):
        need(raw.count(old_text) == 1)
        raw = raw.replace(old_text, replacement)
    paths = {}
    for fee, data in [(0, raw), (4000, shop.php()), (6000, shop.php(True))]:
        paths[fee] = site.dir / f"quote-{fee}.php"
        paths[fee].write_bytes(data)
    return paths


def observe(site, pool, paths, unit, fee, clock_gap=False):
    old.until((old.now() // 1000 + 1) * 1000 + 5)
    edit = rec(php, site, "set", unit, fee)
    if clock_gap:
        old.until((edit[1]["at"] // 1000 + 1) * 1000 + 5)
    csv = pool.submit(rec, woo.export, site)
    products = pool.submit(rec, php, site, "products")
    with patch.object(base, "PHP", paths[edit[1]["fee"]]):
        jobs = {
            sku: pool.submit(rec, base.call, site, "quote", sku) for sku in base.SKUS
        }
        r = csv.result()
        r[1] = r[1].decode("ascii")
        carts = {sku: j.result() for sku, j in jobs.items()}
    return {"edit": edit, "csv": r, "products": products.result(), "carts": carts}


def event(db, op, *args, watch=None):
    now = old.now()
    result = wake.device.handle(db, [op, now, *args], watch)
    return [now, result, old.now()]


def consume(db, public, clocks):
    def read_clock():
        clocks.append(old.now())
        return clocks[-1]

    guard = scout.Guard(SERIES, public)
    _, end, raw = guard.pair(scout.now() + wake.IO_TIMEOUT)
    need(guard.signature() == guard.seen)
    return wake.consume(db, wake.Snapshot(SERIES, end, raw), read_clock)


def checkout(site, paths, db, public, name, row):
    edit = row["edit"][1]
    saved, sale = edit["at"], edit["until"]
    consent = name != "withdrawn"
    row["consent"] = consent
    journal = public.read_text("ascii")
    need(journal == row["journal"])
    row["verify"] = event(db, "verify", saved, sale, consent, journal)
    reply = row["verify"][1]
    if reply["status"] != "checkout":
        return
    token = reply.pop("request")
    fee = edit["fee"]
    if name == "shipping":
        row["challenge"] = rec(php, site, "set", "keep", 6000)
        fee = 6000
    with patch.object(base, "PHP", paths[fee]):
        row["fresh"] = rec(base.call, site, "quote", SKU)
    info = {
        "request": token,
        "series": SERIES,
        "saved": saved,
        "sale": sale,
        "consent": consent,
        "cart": row["fresh"][1],
    }
    row["finish"] = event(db, "finish", info)
    row["repeat"] = event(db, "finish", info)


def case(site, pool, paths, folder, name, ops):
    folder.mkdir(mode=0o700)
    db, public = folder / "watch.db", folder / "public.ndjson"
    watch = {"series": SERIES, "sku": SKU, "cap": CAP, "stop": old.now() // 1000 + 120}
    data = {"watch": watch, "arm": event(db, "arm", watch=watch), "steps": []}
    held = False
    for i, (unit, fee) in enumerate(ops):
        row = observe(site, pool, paths, unit, fee, i == 2 and name == "clock_gap")
        data["steps"].append(row)
        raw = row["csv"][1].encode("ascii")
        at, _, _ = source.parse(raw)
        saved = row["edit"][1]["at"]
        if held or saved // 1000 != at:
            row["hold"] = "discontinuity" if held else "clock"
            held = True
            continue
        row["publish"] = rec(source.publish, SERIES, public, raw)
        row["journal"] = public.read_bytes().decode("ascii")
        if i == 1:
            continue
        if name == "late" and i == 2:
            old.until(saved + 1600)
        row["clocks"] = []
        row["consume"] = rec(consume, db, public, row["clocks"])
        if row["consume"][1]["status"] == "fetch":
            need(i == 2)
            checkout(site, paths, db, public, name, row)
    print(
        name,
        {
            key: v[1]["status"]
            for key, v in row.items()
            if key in ("consume", "verify", "finish")
        },
        flush=True,
    )
    return data


def store(smoke):
    with (
        old.lab.isolated() as site,
        ThreadPoolExecutor(4) as pool,
        TemporaryDirectory() as folder,
    ):
        doc = {"before": old.command(site, old.COUNT)}
        paths = scripts(site)
        with patch.object(base, "PHP", paths[4000]):
            doc["seed"] = rec(base.call, site, "edit", "new", *shop.HIGH, *base.NORMAL)
        grant = woo.grant(site, base.SKUS)
        doc["grant"] = grant | {"items": {str(k): v for k, v in grant["items"].items()}}
        if smoke:
            for unit, fee in (
                (95000, 4000),
                ("keep", 6000),
                ("keep", "free"),
                ("regular", 4000),
            ):
                print(observe(site, pool, paths, unit, fee), flush=True)
        else:
            doc["cases"] = {
                name: case(site, pool, paths, Path(folder) / name, name, ops)
                for name, ops in CASES.items()
            }
        doc["after"] = old.command(site, old.COUNT)
        need(doc["before"] == doc["after"] and not doc["after"]["orders"])
    return doc


def measure(smoke=False):
    with patch.object(base, "measure", lambda: store(smoke)):
        return lab.measure()


if __name__ == "__main__":
    if sys.argv[1:] == ["--smoke"]:
        print(measure(True))
    else:
        need(
            sys.argv[1:] == ["--measure"]
            and FILE.resolve() == FILE
            and not FILE.exists()
        )
        initial = sources()
        print("inputs", digest(canonical(initial)), flush=True)
        doc = measure()
        need(initial == sources())
        doc["sources"] = initial
        raw = canonical(doc)
        with FILE.open("xb") as out:
            out.write(raw)
        print(len(raw), digest(raw))

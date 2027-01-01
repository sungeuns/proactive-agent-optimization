"""Independent PHP requests to a temporary Tag 0.2.0 copy. Offline by default."""

import argparse
import hashlib
import json
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/lantern-bell-origin.json"
ROLE = """
if ($role==='bell_origin') {require __DIR__.'/../lantern_bell_origin.php';exit(1);}
"""
SIZES = (1, 5, 26)
MODES = ("loop", "shared", "prime", "current", "cap")
SOURCE = "woocommerce/offerwatch-tag/list.php"


def check(value):
    if not value:
        raise ValueError("Unexpected seller list measurement")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def variant(mode):
    check(mode in MODES[:-1])
    text = (ROOT / SOURCE).read_text()
    if mode in ("loop", "prime"):
        left = text.index("    $current = tariff();")
        right = text.index("    foreach ( OFFERWATCH_TAG", left)
        text = (text[:left] + text[right:]).replace(
            "estimate( wc_get_product( $id ), $current )",
            "estimate( wc_get_product( $id ) )",
        )
    if mode in ("loop", "shared"):
        text = text.replace(
            "    _prime_post_caches( array_keys( OFFERWATCH_TAG['items'] ) );\n", ""
        )
    return text.encode()


def install_copy(dest):
    folder = dest / "wordpress/wp-content/plugins/offerwatch-tag"
    path = folder / "list.php"
    check(path.read_bytes() == variant("current"))
    for mode in MODES[:-1]:
        (folder / f"list-{mode}.php").write_bytes(variant(mode))
    path.write_text("""<?php
$lab_mode=$GLOBALS['input']['mode']??'current';
if (!in_array($lab_mode,['loop','prime','shared','current'],true)) $lab_mode='current';
require __DIR__.'/list-'.$lab_mode.'.php';
""")


def sources():
    names = [
        SOURCE,
        "optional/lantern_bell_origin.php",
        "optional/lantern_bell_shop.py",
        "tools/lantern_bell_plugin.py",
        "woocommerce/offerwatch-tag/offerwatch-tag.php",
        "research/lantern-bell-origin-plan.ko.md",
    ]
    return {n: digest((ROOT / n).read_bytes()) for n in names} | {
        m: digest(variant(m)) for m in MODES[:-1]
    }


def collect(maximum=False):
    from . import lantern_bell_shop as shop

    base = shop.base
    rt = base.woo.runtime
    previous = rt.database
    prices = shop.PRICES | (
        {f"LOC{i:02d}": 111000 for i in range(27, 101)} if maximum else {}
    )
    role = (
        ROLE.replace("__DIR__.'/../lantern_bell_origin.php'", "getcwd().'/max.php'")
        if maximum
        else ROLE
    )
    deploy = shop.plugin.install
    unpack = rt.unpack

    def place(dest):
        for name in (
            "wordpress/wp-content/plugins/woocommerce/assets",
            "wordpress/wp-includes/js",
            "wordpress/wp-admin/js",
            "wordpress/wp-content/themes",
            "opcache",
        ):
            path = dest / name
            target = Path(space) / name
            target.mkdir(parents=True)
            path.parent.mkdir(exist_ok=True, parents=True)
            if name == "opcache":
                path.rmdir()
            path.symlink_to(target, target_is_directory=True)
        unpack(dest)

    def setup(dest):
        if maximum:
            test = (
                (ROOT / "optional/lantern_bell_origin.php")
                .read_text()
                .replace("[1,5,26]", "[100]")
            )
            (dest / "max.php").write_text(
                test.replace(
                    "__DIR__.'/woo/patch.php'",
                    repr(str(ROOT / "optional/woo/patch.php")),
                )
            )
        deploy(dest)
        install_copy(dest)

    @contextmanager
    def disk(dest, location, exe, env):
        with tempfile.TemporaryDirectory(
            dir=ROOT / "artifacts", prefix="origin-tmp-"
        ) as tmp:
            (dest / "db").symlink_to(tmp, target_is_directory=True)
            with previous(dest, location, exe, dict(env, TMPDIR=tmp)) as pwd:
                yield pwd

    with (
        tempfile.TemporaryDirectory(
            dir=ROOT / "artifacts", prefix="origin-files-"
        ) as space,
        patch.object(rt, "unpack", place),
        patch.object(rt, "database", disk),
        patch.object(shop.plugin, "install", setup),
        shop.install(),
        patch.object(base.woo, "ROLE", role + shop.ROUTE + base.woo.ROLE),
        patch.object(base.woo, "PRICES", prices),
        base.woo.shop() as (ask, _, _),
    ):
        doc = {
            "source": sources(),
            "plugin": ask("tag", op="activate"),
            "versions": ask("versions"),
            "rows": [],
        }
        if maximum:
            doc["max_plan"] = digest(
                (ROOT / "research/lantern-bell-origin-max-plan.ko.md").read_bytes()
            )
        until = shop.now() // 1000 + 3600
        last = {}
        for phase in range(6):
            if phase in (0, 2):
                ask("terms", cost=3000, threshold=120000 if phase == 0 else 100000)
            if phase == 4:
                check(ask("bell_origin", mode="price") == {"price": 97000})
            for count in (100,) if maximum else SIZES:
                for mode in MODES if phase % 2 == 0 else reversed(MODES):
                    tag = last.get((count, mode))
                    r = ask(
                        "bell_origin", mode=mode, count=count, until=until, etag=tag
                    )
                    check(
                        r["impl"] == f"list-{'current' if mode == 'cap' else mode}.php"
                    )
                    last[count, mode] = r["etag"]
                    doc["rows"].append([phase, count, mode, tag, r])
            print(phase, flush=True)
        doc["orders"] = ask("orders")
        return doc


def expected(phase, count):
    rates = {}
    for i in range(1, count + 1):
        price = (97000 if phase >= 4 else 100000) if i == 1 else 111000
        free = price >= (100000 if phase >= 2 else 120000)
        rates[f"LOC{i:02d}"] = [price, 0 if free else 3000]
    body = json.dumps(
        {"v": 1, "items": dict(sorted(rates.items()))}, separators=(",", ":")
    )
    return body, 'W/"' + digest(body.encode()) + '"'


def verify(doc):
    check(doc["source"] == sources())
    maximum = "max_plan" in doc
    sizes = (100,) if maximum else SIZES
    if maximum:
        check(
            doc["max_plan"]
            == digest(
                (ROOT / "research/lantern-bell-origin-max-plan.ko.md").read_bytes()
            )
        )
    check(
        doc["orders"] == {"count": 0}
        and doc["plugin"] == {"enabled": True, "theme": "ipsum"}
    )
    check(
        doc["versions"]["woocommerce"] == "11.4.1"
        and len(doc["rows"]) == 30 * len(sizes)
    )
    stats = {}
    seen = {}
    for phase, count, mode, prior, r in doc["rows"]:
        check(
            count in sizes
            and mode in MODES
            and phase == len(stats.get((count, mode), []))
        )
        check(phase in range(6))
        check(r["impl"] == f"list-{'current' if mode == 'cap' else mode}.php")
        check(
            type(r["query"]) is type(r["total"]) is type(r["ns"]) is int
            and 0 < r["query"] < r["total"]
            and r["ns"] > 0
        )
        check(prior == seen.get((count, mode)))
        if mode == "cap":
            check(
                r["status"] == 200
                and r["etag"] is None
                and json.loads(r["body"]) == [{"sku": "LOC01"}]
            )
        else:
            body, tag = expected(phase, count)
            check(r["etag"] == tag)
            if phase % 2:
                check(prior == tag and r["status"] == 304 and r["body"] == "")
            else:
                check(prior != tag and r["status"] == 200 and r["body"] == body)
            seen[count, mode] = tag
        stats.setdefault((count, mode), []).append((r["query"], r["total"]))
    for rows in stats.values():
        check(len(rows) == 6)
    return stats


PINS = [
    "8fd17b3672e3b20ebf7a0156747d7bec4f2df66cb36b73e12d16b5c03ea5fbdd",
    "c117895569566a9096c725f7332e102daf9acfac06758e47b5eeb000d7a785c3",
]


def load(maximum=False):
    path = OUT.with_name("lantern-bell-origin-max.json") if maximum else OUT
    raw = path.read_bytes()
    check(digest(raw) == PINS[maximum])
    return json.loads(raw)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--measure", type=Path)
    parser.add_argument("--maximum", action="store_true")
    args = parser.parse_args()
    if args.measure:
        if args.measure.exists():
            parser.error("Supply an unused file")
        doc = collect(args.maximum)
        verify(doc)
        with args.measure.open("x") as f:
            json.dump(doc, f, sort_keys=True)

    else:
        for maximum in [False, True]:
            for key, rows in verify(load(maximum)).items():
                print(key, rows)

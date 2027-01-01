"""Local WooCommerce cart comparison for shared and address-specific shipping quotes."""

import argparse
import json
import shutil
import socket
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from itertools import product
from math import comb
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from .woo import runtime as rt

ROOT = rt.ROOT
PHP = Path(__file__).with_suffix(".php")
OUT = ROOT / "results/measured/catch-renew-relaycart-zone.json"
PIN = "15dd725a8bf362b25accb09f0b3af2a4c33521b4639a9402ac8ed88a95c35831"
ZONES = [
    ["Range", "04520...04531", 3000],
    ["Prefix", "045*", 4000],
    ["Country", None, 6000],
]
PRICES = {"A": 99999, "B": 100000, "C": 100001, "D": 99999}
REFERENCE_TOTAL = 101000
VERSIONS = {"wordpress": "7.2", "woocommerce": "11.4.1", "php": "8.5.4"}
CODES = [
    f"{n:05d}" for n in (*range(4520, 4532), *range(4514, 4520), *range(4532, 4538))
] + [
    "04499",
    "04600",
    "06236",
    "12345",
    "16517",
    "21554",
    "30103",
    "35242",
    "41911",
    "48058",
    "61945",
    "63122",
]
SPECIAL = {"04531", "04537", "63122"}
PROFILES = {
    "paidFirst": (False, None),
    "rate": (False, "rate"),
    "hide": (True, None),
    "fee": (True, "fee"),
    "building": (True, "building"),
}
FIELDS = [
    "sku",
    "postcode",
    "unit",
    "resolvedZone",
    "item",
    "class",
    "rates",
    "shipping",
    "fees",
    "total",
]


def need(value):
    if not value:
        raise ValueError("Unexpected cart zone evidence")


def sources():
    return rt.PACKAGES | {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (PHP, rt.HERE / "runtime.py", rt.HERE / "bootstrap.php")
    }


def measure():
    need(
        Path.cwd() == Path("/lab")
        and socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
    )
    bootstrap = (rt.HERE / "bootstrap.php").read_text()
    marker = "if ($role==='store_return')"
    need(bootstrap.count(marker) == 1)
    data = {"sources": sources(), "fields": FIELDS, "profiles": {}}
    with TemporaryDirectory() as tmp, patch.object(rt, "HERE", Path(tmp)):
        (rt.HERE / "bootstrap.php").write_text(
            bootstrap.replace(
                marker, "if ($role==='region') require __DIR__.'/trial.php';\n" + marker
            )
        )
        (rt.HERE / "trial.php").write_bytes(PHP.read_bytes())
        for hide in (False, True):
            with rt.store(bytecode=True) as run:
                versions = run("versions")
                need(
                    run("region", op="setup", hide=hide, zones=ZONES, prices=PRICES)
                    == [4]
                )
                before = run("region", op="snapshot")
                for name, (flag, hook) in PROFILES.items():
                    if hide != flag:
                        continue
                    print(name, file=sys.stderr, flush=True)
                    cases = list(product(PRICES, CODES, (1, 2)))

                    def probe(case, run=run, hook=hook):
                        sku, code, unit = case
                        return run(
                            "region",
                            op="probe",
                            sku=sku,
                            zip=code,
                            unit=unit,
                            hook=hook,
                        )

                    with ThreadPoolExecutor(max_workers=4) as pool:
                        rows = list(pool.map(probe, cases))
                    data["profiles"][name] = {
                        "versions": {
                            k: versions[k] for k in ("wordpress", "woocommerce", "php")
                        },
                        "snapshot": before,
                        "hook": hook,
                        "rows": rows,
                    }
                need(run("region", op="snapshot") == before)
    return data


def replay():
    bwrap = shutil.which("bwrap")
    need(bwrap)
    cmd = [
        bwrap,
        "--die-with-parent",
        "--new-session",
        "--unshare-net",
        "--unshare-pid",
        "--unshare-ipc",
        "--clearenv",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
    ]
    for src in (Path("/usr"), Path("/etc"), ROOT / "optional", rt.LAB):
        need(src.resolve(strict=True) == src)
        dst = Path("/lab") / src.relative_to(ROOT) if src.is_relative_to(ROOT) else src
        cmd += ["--ro-bind", src, dst]
    cmd += [
        "--chdir",
        "/lab",
        "--setenv",
        "HOME",
        "/tmp",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--setenv",
        "PATH",
        "/usr/bin",
        "--",
        "/usr/bin/python3",
        "-B",
        "-S",
        "-m",
        "optional.catch_renew_relaycart_zone",
        "--inside",
    ]
    return json.loads(
        subprocess.check_output(cmd, env={}, stdin=subprocess.DEVNULL, timeout=900)
    )


def snapshot(hide):
    return {
        "zones": [zone + [1500, 100000] for zone in ZONES],
        "hide": hide,
        "orders": 0,
    }


def expected(sku, code, unit, hide, hook):
    # Independent fixture-specific oracle, not a general postcode resolver.
    if "04520" <= code <= "04531":
        zone, fee = "Range", 3000
    elif code.startswith("045"):
        zone, fee = "Prefix", 4000
    else:
        zone, fee = "Country", 6000
    price = PRICES[sku]
    if sku == "D":
        fee += 1500
    if hook == "rate" and code in SPECIAL:
        fee += 1200
    rates = [["flat_rate", fee, True]]
    if price >= 100000:
        if hide:
            rates = []
            fee = 0
        rates.append(["free_shipping", 0, hide])
    extra = 2000 if hook == "fee" and code in SPECIAL else 0
    if hook == "building" and unit == 2:
        extra = 2500
    return [
        sku,
        code,
        unit,
        zone,
        price,
        "bulky" if sku == "D" else "",
        rates,
        fee,
        extra,
        price + fee + extra,
    ]


def certified(name, profile):
    # The controlled harness is the only authority here. Identical zone settings
    # and past matching totals by themselves cannot certify a live merchant.
    return (
        name in ("paidFirst", "hide")
        and profile.get("hook", "unknown") is None
        and profile.get("snapshot") == snapshot(name == "hide")
        and profile.get("versions") == VERSIONS
    )


def group_keys(name, profile, row, index):
    # Inputs are known before selecting a representative. Keep deployment and
    # configuration scopes independent by invoking this once per profile.
    sku = row["sku"]
    zone = row["resolvedZone"]
    price = PRICES[sku]
    keys = {
        "guest": index,
        "postcode": (sku, row["postcode"]),
        "amount": price,
        "sku": sku,
        "amountZone": (price, zone),
        "zone": (sku, zone),
        "restricted": index,
        "restrictedFree": index,
    }
    if certified(name, profile):
        keys["restricted"] = (sku, zone)
        # Only the default KRW total is compared, never delivery time or an
        # orderable shipping-method instance. All three thresholds must be met.
        all_free = profile["snapshot"]["hide"] and all(
            price >= rule[-1] for rule in profile["snapshot"]["zones"]
        )
        keys["restrictedFree"] = (sku, None if all_free else zone)
    return keys


def compare(groups):
    summary = Counter(
        dict.fromkeys(
            (
                "requests",
                "mixed",
                "firstWrong",
                "shippingWrong",
                "bestWrong",
                "worstWrong",
                "falseBeats",
                "missedBeats",
                "pairs",
                "differingPairs",
            ),
            0,
        )
    )
    for group in groups.values():
        totals = Counter(row["total"] for row in group)
        summary["requests"] += 1
        summary["mixed"] += len(totals) > 1
        summary["firstWrong"] += len(group) - totals[group[0]["total"]]
        summary["shippingWrong"] += sum(
            row["shipping"] != group[0]["shipping"] for row in group
        )
        summary["bestWrong"] += len(group) - max(totals.values())
        summary["worstWrong"] += len(group) - min(totals.values())
        summary["falseBeats"] += sum(
            group[0]["total"] < REFERENCE_TOTAL <= row["total"] for row in group
        )
        summary["missedBeats"] += sum(
            row["total"] < REFERENCE_TOTAL <= group[0]["total"] for row in group
        )
        pairs = comb(len(group), 2)
        summary["pairs"] += pairs
        summary["differingPairs"] += pairs - sum(comb(n, 2) for n in totals.values())
    return dict(summary)


def validate(data):
    need(
        data["sources"] == sources()
        and data["fields"] == FIELDS
        and set(data["profiles"]) == set(PROFILES)
    )
    analyses = {}
    for name, (hide, hook) in PROFILES.items():
        profile = data["profiles"][name]
        need(
            profile["versions"] == VERSIONS
            and profile["snapshot"] == snapshot(hide)
            and profile["hook"] == hook
        )
        cases = product(PRICES, CODES, (1, 2))
        groups = defaultdict(lambda: defaultdict(list))
        for index, (case, raw) in enumerate(zip(cases, profile["rows"], strict=True)):
            need(raw == expected(*case, hide, hook))
            row = dict(zip(FIELDS, raw, strict=True))
            for mode, key in group_keys(name, profile, row, index).items():
                groups[mode][key].append(row)
        analyses[name] = {mode: compare(buckets) for mode, buckets in groups.items()}
    return analyses


def read():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def main():
    if sys.argv[1:] == ["--inside"]:
        print(json.dumps(measure()))
        return
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    cli.add_argument("--details", action="store_true")
    args = cli.parse_args()
    data = read()
    results = validate(data)
    if args.replay:
        need(data == replay())
    if args.details:
        print(json.dumps(results, indent=2))
        return
    for name, table in results.items():
        print(
            name,
            table["guest"]["requests"],
            "carts, zone conflicts",
            table["zone"]["mixed"],
            "restricted requests",
            table["restricted"]["requests"],
        )


if __name__ == "__main__":
    main()

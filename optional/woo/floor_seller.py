"""One-item, whole-country floors in a closed synthetic seller model."""

import argparse
import importlib.util
import json
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from . import runtime
from .basket_store import insert
from .floor_seller_audit import audit

RESULT = runtime.ROOT / "results/floor-seller.json"
CASES = (
    "single",
    "threshold",
    "multiple",
    "either",
    "both",
    "split",
    "additional",
    "automatic",
    "personal_shipping",
    "unsigned",
    "local",
)
COUNTRIES = ("KR", "JP")


@contextmanager
def fixture():
    spec = importlib.util.spec_from_file_location("local_floor", runtime.__file__)
    lab = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lab)
    with TemporaryDirectory(prefix="ow-floor-", dir="/tmp") as tmp:
        base = Path(tmp)
        for filename in ("patch", "fixture", "zones", "floor_seller"):
            shutil.copyfile(
                runtime.HERE / (filename + ".php"), base / (filename + ".php")
            )
        (base / "bootstrap.php").write_text(
            insert(
                (runtime.HERE / "bootstrap.php").read_text(),
                "if ($role==='rest') {",
                """if ($role==='floor') {
    require __DIR__.'/floor_seller.php';
    ow_reply(fs_run($input));
}
""",
            )
        )
        lab.HERE = base
        with lab.store(bytecode=True) as ask:
            ask("seed", items=[{"sku": "LAMP", "price": 110000}])
            ask("zones", op="setup")
            yield ask


def minimum(facts):
    if type(facts) is not dict or set(facts) != {
        "price",
        "discount",
        "flat",
        "mode",
        "minimum",
        "grants",
    }:
        return None
    if (
        type(facts["grants"]) is not bool
        or facts["mode"] not in ("min_amount", "either", "both")
        or type(facts["flat"]) is not list
        or not facts["flat"]
        or any(
            type(v) is not int or not 0 <= v < 2**52
            for v in (
                facts["price"],
                facts["discount"],
                facts["minimum"],
                *facts["flat"],
            )
        )
        or not 0 < facts["discount"] < facts["price"]
    ):
        return None
    floor = []
    for coupon in (False, True):
        payable = facts["price"] - int(coupon) * facts["discount"]
        qualifies = payable >= facts["minimum"]
        grant = coupon and facts["grants"]
        waiver = {
            "min_amount": qualifies,
            "either": qualifies or grant,
            "both": qualifies and grant,
        }[facts["mode"]]
        floor.append(payable + (0 if waiver else min(facts["flat"])))
    return min(floor)


def public(country, facts):
    if country not in COUNTRIES:
        raise ValueError("Unrecognized region")
    amount = minimum(facts)
    result = {"sku": "LAMP", "country": country, "complete": amount is not None}
    if amount is not None:
        result["minimum_krw"] = amount
    return result


def contexts(name, country):
    for local in [False, True] if country == "KR" and name == "local" else [False]:
        for buyer in (False, True):
            actions = ["none", "public"]
            if name == "additional" and buyer:
                actions.extend(["extra", "pair"])
            for action in actions:
                yield {"local": local, "buyer": buyer, "action": action}


def run():
    results = []
    with fixture() as ask:
        for name in CASES:
            ask("floor", op="prepare", case=name)
            policy = ask("floor", op="policy")
            print(name, policy, flush=True)
            rows = []
            for country in COUNTRIES:
                carts = [
                    context | ask("floor", op="cart", country=country, **context)
                    for context in contexts(name, country)
                ]
                fact = policy["facts"][country]
                total = minimum(fact)
                best = min(t for c in carts for fee, t in c["selected"])
                print(country, total, best, carts[1]["auto"], flush=True)
                rows.append(
                    {"country": country, "carts": carts, "policy": fact, "floor": total}
                )
            results.append({"name": name, "zones": rows, "queries": policy["queries"]})
        return {
            "cases": results,
            "orders": ask("orders")["count"],
            "versions": ask("versions"),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--verify", action="store_true")
    mode.add_argument("--offline", action="store_true")
    parser.add_argument("--preview", choices=CASES)
    args = parser.parse_args()
    data = json.loads(RESULT.read_bytes()) if args.offline else run()
    report = audit(data)
    for entry in data["cases"]:
        for zone in entry["zones"]:
            if minimum(zone["policy"]) != zone["floor"]:
                raise ValueError("Changed source policy")
    if args.preview:
        selected = next(
            entry for entry in data["cases"] if entry["name"] == args.preview
        )
        print(
            json.dumps(
                [public(zone["country"], zone["policy"]) for zone in selected["zones"]]
            )
        )
    else:
        print(json.dumps(report))
    encoded = (
        json.dumps(data, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
        + "\n"
    )
    if args.measure:
        with RESULT.open("x") as file:
            file.write(encoded)
    if RESULT.read_text() != encoded:
        raise ValueError("Result differs")


if __name__ == "__main__":
    main()

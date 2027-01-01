"""Observe per-user limits on one synthetic guest cart; never create an order."""

import argparse
import json
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require, unique

from . import allowance as a
from . import bookmark as b

ROOT = b.runtime.ROOT
OUT = ROOT / "results/measured/lantern-identity.json"
PHP = Path(__file__).with_suffix(".php")
PLAN = ROOT / "research/lantern-identity-plan.ko.md"
PIN = "f6c383d69fea777c0fc1f74d6397940f190a93230f9c889f5c84e05fdaf495cf"
HOOK = """
if ($role==='li_stage') {
  $GLOBALS['wp_filter']['wp_loaded'][PHP_INT_MAX][]=[
      'function'=>static function() use ($input){
          require _LI_PHP_;
          ow_reply(li_run($input['stage']));
      },'accepted_args'=>0];
}
""".replace("_LI_PHP_", json.dumps(str(PHP)))
STAGES = [
    "blank",
    "before",
    "ownerBefore",
    "blankAfter",
    "prior",
    "case",
    "fresh",
    "owner",
    "latePrior",
    "lateFresh",
    "switched",
    "consume",
    "consumed",
]


def sources():
    return {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in [
            PLAN,
            PHP,
            ROOT / "optional/recheck_coupon.php",
            ROOT / "optional/woo/rest.php",
            ROOT / "optional/woo/fixture.php",
        ]
    }


def measure():
    d = {"sources": sources(), "stages": {}}
    with patch.object(a, "BOOT", a.BOOT + HOOK), b.shop(allowance=True) as (ask, req):
        a.setup(ask, req)
        d["versions"] = ask("versions")
        d["terms"] = ask("terms", cost=15000, threshold=94200, before_coupon=False)
        require(ask("li_stage", stage="init") == {"uses": 0})
        for stage in STAGES:
            if stage == "blankAfter":
                require(ask("li_stage", stage="record") == {"uses": 2})
            print(stage, flush=True)
            d["stages"][stage] = ask("li_stage", stage=stage)
            print(d["stages"][stage], flush=True)
        d["end"] = ask("li_stage", stage="end")
    return d


def replay(authorized, fetch):
    """Offline decision on this experiment's observations, never a checkout promise."""
    if authorized() is not True:
        return "stop"
    row = fetch()
    if authorized() is not True:
        return "stop"
    if (
        row.get("cartEmail") is not True
        or row.get("posted") is not True
        or row.get("bound") is not True
        or row.get("retained") is not True
        or type(row.get("errors")) is not int
        or row["errors"] != 0
        or type(row.get("total")) is not int
        or row["total"] != 94200
    ):
        return "hold"
    return "candidate"


def expected(stage):
    """Independent expectations for addresses and the order of fixture changes."""
    require(stage in STAGES)
    known = stage not in ("blank", "blankAfter")
    entered = known and stage not in ("latePrior", "lateFresh")
    old = stage in ("prior", "case", "latePrior", "switched", "consume", "consumed")
    owner = stage == "owner"
    prior = (
        0
        if stage in ("blank", "before", "ownerBefore")
        else 3
        if stage == "consumed"
        else 2
    )
    return {
        "cartEmail": entered,
        "posted": known,
        "bound": entered and stage != "switched",
        "byEmail": int(old) if known else None,
        "byAccount": int(owner),
        "prior": prior,
        "uses": prior + int(stage == "consume"),
        "retained": True,
        "errors": int(old or owner),
        "requests": 5,
        "total": 94200,
    }


def check(data):
    require(data["sources"] == sources())
    require(
        data["versions"]["woocommerce"] == "11.4.1"
        and data["versions"]["wordpress"] == "7.2"
    )
    require(data["terms"] == {"fee": 15000, "minimum": 94200, "before_coupon": False})
    require(data["end"] == {"orders": 0, "uses": 3})
    stages = data["stages"]
    require(stages.keys() == set(STAGES))
    for key, row in stages.items():
        truth = expected(key)
        require(row == truth and all(type(row[k]) is type(truth[k]) for k in row))
    cases = list(stages.values())
    named = [r for r in cases if r["bound"]]
    candidates = {
        k
        for k, v in stages.items()
        if replay(lambda: True, lambda row=v: row) == "candidate"
    }
    require(candidates == {"before", "ownerBefore", "fresh"})
    return {
        "carts": len(cases),
        "storeCalls": sum(r["requests"] for r in cases),
        "postErrors": sum(r["errors"] for r in cases),
        "noPostedAddress": sum(not r["posted"] for r in cases),
        "sameAddress": len(named),
        "sameAddressErrors": sum(r["errors"] for r in named),
        "candidates": len(candidates),
        "orders": data["end"]["orders"],
    }


def load():
    body = OUT.read_bytes()
    require(sha256(body).hexdigest() == PIN)
    data = json.loads(body, object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--measure",
        action="store_true",
        help="Start a new isolated WooCommerce lab without replacing the archive",
    )
    print(json.dumps(check(measure() if parser.parse_args().measure else load())))


if __name__ == "__main__":
    main()

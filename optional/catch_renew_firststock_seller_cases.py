"""Deterministic seller prices, shipping and out-of-stock schedule."""

from hashlib import sha256
from pathlib import Path

from . import catch_renew_firstfleet_seller_live as fleet
from . import catch_renew_firststock_seller_live as lab

ROOT = lab.runtime.ROOT
HERE = lab.HERE
PLAN = ROOT / "research/catch-renew-firststock-seller-plan.ko.md"
LAB = HERE / "catch_renew_firststock_seller_lab.php"
ROUNDS = 128
RETURNS = (2, 33, 34, 65, 66, 67, 97, 99, 107, 127, 128)


def inputs(t):
    available = [True] * 10
    if 2 <= t <= 33:
        available[0] = False
    elif 66 <= t <= 97:
        available[(t - 66) % 10] = False
    elif 98 <= t <= 127:
        for i in range(1 + (t - 98) % 10):
            available[(i + 3 * t) % 10] = False
    fee = 5000 + int(t % 4 in (2, 3))
    totals = [
        100000 + int(not available[0]),
        100000,
        100000 + int(t == 3),
        100000 + int(t % 5 == 0),
        95000 + fee,
        99000 + (t * 237) % 3000,
        100001 - int(t in (33, 66, 97, 128)),
        100001,
        100000 + int(not available[8]),
        100100 - t,
    ]
    return {
        "prices": [x - fee for x in totals],
        "stock": available,
        "fee": fee,
        "ttl": 900,
    }


def sources():
    files = [
        PLAN,
        LAB,
        Path(__file__),
        Path(lab.__file__),
        Path(fleet.__file__),
        fleet.PLUGIN,
        lab.PLUGIN,
        HERE / "catch_renew_firststock_seller_trial.py",
        HERE / "catch_renew_firststock_seller_run.sh",
        HERE / "catch_renew_firstinbox_store.php",
        HERE / "woo/bootstrap.php",
        Path(lab.runtime.__file__),
    ]
    return {
        str(p.resolve().relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in files
    }

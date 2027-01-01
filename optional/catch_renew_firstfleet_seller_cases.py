"""Deterministic merchant trajectories, shared by ten isolated controls and the joint store."""

from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
N = 10
ROUNDS = 26
RETURN = (7, 16, 23)
BAD = 2


def inputs(t):
    fee = (5000, 6000, 4000, 0, 9000)[t % 5]
    totals = (
        103600 - 100 * t,
        94200 + 200 * t,
        100000,
        95000 + fee,
        97500 + fee // 2,
        (101000, 100000, 101000, 98000)[t % 4],
        103000 - 100 * t if t < 24 else 102600 - 300 * (t - 24),
        100001 - 2 * (t % 2),
        97000 + (123 * t * t + 89 * t) % 6001,
        fee + (109999, 1, 94000, 95000)[t % 4],
    )
    return [x - fee for x in totals], fee


def sources():
    paths = [
        "research/catch-renew-firstfleet-seller-plan.ko.md",
        "woocommerce/offerwatch-firstfleet/offerwatch-firstfleet.php",
        "optional/woo/bootstrap.php",
        "optional/woo/runtime.py",
        "optional/catch_renew_firstinbox_store.php",
        *(
            "optional/catch_renew_firstfleet_seller_" + f
            for f in ("live.py", "trial.py", "lab.php", "run.sh", "cases.py")
        ),
    ]
    return {p: sha256((ROOT / p).read_bytes()).hexdigest() for p in paths}

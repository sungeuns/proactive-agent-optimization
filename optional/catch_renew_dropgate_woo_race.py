"""Sequential checks while one seller edit runs independently in the disposable lab."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256

from . import catch_renew_dropgate_woo as fixture
from .catch_renew_dropgate_woo_check import now

ORIGINAL = "1c46af6aa070f70bcf3ce0fb02432f6dee8dfd85ca597c49168baa0d64ff687f"
PLAN = fixture.ROOT / "research/catch-renew-dropgate-woo-race-plan.ko.md"
BASE = (100000, 1, 0)
PATH = [(100000, 1, 10001), BASE, (100000, 0, 0), BASE] * 2 + [
    (120000, 1, 0),
    BASE,
    BASE,
]


def run():
    data = {"plan": sha256(PLAN.read_bytes()).hexdigest(), "steps": []}
    with fixture.shop() as shop, ThreadPoolExecutor(1) as pool:
        data["baseline"] = shop.edit(*BASE)
        for target in PATH:
            future = pool.submit(shop.edit, *target, lead=40)
            note = shop.notice()
            received = now()
            checks = []
            while not future.done() and len(checks) < 100:
                checks.append(shop.quote())
            edit = future.result()
            row = {
                "edit": edit,
                "note": note,
                "received": received,
                "checks": checks,
                "oracle": shop.oracle(),
            }
            print(target, [(q["version"], q["amount"]) for q in checks], flush=True)
            data["steps"].append(row)
    return data

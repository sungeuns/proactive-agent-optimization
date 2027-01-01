"""Two local exercises and a canceled subscription. Never accepts a remote address."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import perks, sub_page
from tools.sub_loop import lab, wait_update

AT = "2030-03-15T05:00:00Z"
END = "2030-03-15T05:15:00Z"


def record(version):
    return (
        "STORE",
        version,
        {
            "public_approved": True,
            "sku": "LAMP",
            "price": 110000,
            "shipping": 15000,
            "threshold": 100000,
            "until": END,
            "coupons": [
                {
                    "sku": "LAMP",
                    "kind": "fixed_cart",
                    "code": "perk01",
                    "amount": 15000,
                    "free": version % 2 == 0,
                    "minimum": 0,
                }
            ],
        },
    )


def run():
    local = {
        "synthetic_approved": True,
        "sku": "LAMP",
        "allowed": ["perk01"],
        "ceiling": 100000,
        "expires": END,
    }
    out = {}
    with lab(record(1)) as site, TemporaryDirectory() as temp:
        for mode in ("header", "embedded"):
            history = []
            sub = site.client(Path(temp) / f"{mode}.db")

            def observe(phase, sub=sub, history=history):
                _, v, doc = sub.read()
                decision = perks.rank(doc, local, AT)
                rows = decision["candidates"]
                history.append(
                    {
                        "step": phase,
                        "revision": v,
                        "estimate": rows[0]["estimate"] if rows else None,
                    }
                )

            site.current = record(1)
            site.discover(sub, mode)
            site.request(sub)
            site.current = record(2)
            # This broadcaster has no replay while a lease is pending.
            sub_page.check(site.deliver(sub) is None)
            site.verify(sub)
            observe("confirmed_without_catch_up")
            site.refresh(sub)
            observe("caught_up")
            site.current = record(3)
            sub_page.check(site.deliver(sub) == 204)
            observe("delivery_removed")
            site.request(sub)
            site.verify(sub)

            def after_backup(site=site, sub=sub):
                site.current = record(4)
                sub_page.check(site.deliver(sub) == 204)

            updated = wait_update(
                site,
                sub,
                sub.read(),
                backup_ms=5,
                cutoff_ms=3000,
                after_refresh=after_backup,
            )
            sub_page.check(updated == record(4))
            for event in (4, 3):
                sub_page.check(site.deliver(sub, record(event)) == 204)
            observe("renewed_and_replayed")
            site.request(sub, "unsubscribe")
            site.verify(sub)
            site.current = record(5)
            sub_page.check(site.deliver(sub) is None and sub.read()[1] == 4)
            out[mode] = {
                "observed": history,
                "unsubscribed": sub.closed,
                "requests": len(sub.events),
            }
    return {"loopback_only": True, "exercise": out}


if __name__ == "__main__":
    if sys.argv[1:]:
        sub_page.main()
    else:
        print(json.dumps(run(), indent=2))

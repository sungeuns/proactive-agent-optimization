"""Drive two loopback servers for a virtual seven days, with a cold restart."""

import json
import tempfile

from pao.core import require
from pao.demo import offer
from pao.http import Lab

DAY = 86400
START = 1893456000  # 2030-01-01 UTC


def run():
    now = START

    def clock():
        return now

    def quote(version, total=1000000, sku="Q", stock=True):
        return offer(version, total, sku=sku, stock=stock, until=START + 8 * DAY)

    with tempfile.TemporaryDirectory() as folder:
        with Lab(folder, clock=clock, auto=False) as lab:
            lab.publish(quote(1))
            lab.publish(quote(1, sku="S"))
            lab.publish(quote(1, sku="R", stock=False))

            def enroll(**params):
                return {
                    lab.watch(approved=True, ttl=7 * DAY, **params) for _ in range(6)
                }

            immediate = enroll()
            tighter = enroll(ceiling=650000)
            revoked = enroll()
            no_change = enroll(sku="S")
            restock = enroll(sku="R", kind="restock")
            expired = enroll(ceiling=500000)
            setup_reads = lab.counts["offer_reads"]
            now += DAY
            # Q went on sale. Stop both services with pending deliveries.
            queued = lab.publish(quote(2, 700000))
            require(queued == 24 and not lab.agent.receipts())

        with Lab(folder, clock=clock, auto=False) as lab:
            now += 30
            for sid in revoked:
                lab.revoke(sid)
            lab.flush()
            first = lab.agent.receipts()
            require({r["sub"] for r in first} == immediate)
            require(all(r["received"] == START + DAY + 30 for r in first))
            # One day later an item reappears just over budget.
            now = START + 2 * DAY
            lab.publish(quote(2, 700001, sku="R"))
            lab.flush()
            require(len(lab.agent.receipts()) == 6)
            now += 60
            lab.publish(quote(3, 700000, sku="R"))
            lab.flush()
            now = START + 3 * DAY
            lab.publish(quote(3, 650000))
            lab.flush()
            prior = lab.agent.receipts()
            require({r["sub"] for r in prior} == immediate | tighter | restock)
            require(len(prior) == 18)
            # The same committed revision is a no-op.
            require(lab.publish(quote(3, 650000)) == 0)
            now = START + 7 * DAY
            require(lab.publish(quote(4, 500000)) == 0)
            lab.flush()
            rows = lab.agent.receipts()
            require(rows == prior)
            require(not lab.shop.ready())
            return {
                "environment": "synthetic, loopback HTTP, manual dispatch, virtual clock",
                "virtual_days": 7,
                "grants": 36,
                "queued_at_restart": queued,
                "setup_reads": setup_reads,
                "post_restart_callbacks": lab.counts["attempts"],
                "post_restart_offer_reads": lab.counts["offer_reads"],
                "receipts": len(rows),
                "receipts_by_group": {
                    label: sum(r["sub"] in group for r in rows)
                    for label, group in (
                        ("day_1_discount", immediate),
                        ("day_2_restock", restock),
                        ("day_3_discount", tighter),
                        ("revoked_while_queued", revoked),
                        ("unchanged", no_change),
                        ("discount_at_expiry", expired),
                    )
                },
            }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))

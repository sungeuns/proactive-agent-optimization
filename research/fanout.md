# How much can a shared subscription save?

**100 watches on one public offer took five callbacks and five change reads.** Individual subscriptions took 500 callbacks and 450 reads. Both arms produced the same 100 local inbox decisions. The 100× and 90× factors count requests under high overlap. Each watch still needs a local grant, an outcome and an inbox write when eligible. For 100 distinct offers the factors were both 1×.

## Reproduce

~~~sh
python3 -B -m experiments.fanout --check
python3 -B -m unittest discover -s tests -p test_fanout.py -v
~~~

The [runner](../experiments/fanout.py) uses real HTTP on loopback, separate temporary SQLite stores, synthetic offers and a clock fixed during each update. Run without `--check` to regenerate [the counts](../results/fanout.json). All changes are flushed before the next one. Every watch has an independently assigned first valid version, total, SKU, kind and simulated receipt second. The run fails on any mismatch, extra receipt or missing member. Tokens and random transport IDs differ.

The initial price is KRW 1,000,000. The next three totals stay above both limits. At 700,000 the even-indexed members of each cohort finish. The others finish at 650,000. The individual baseline, like the shared path, acknowledges later callbacks for completed watches without a new read. This accounts for the difference between callback and read factors. One verification callback and two setup reads are incurred per subscription. Registration RPCs, merchant writes, local processing, bytes and device delivery are outside the change counts.

| Simultaneous watches | Public SKUs | Setup reads, individual → shared | Change callbacks | Change reads | Local receipts per arm |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 1 | 2 → 2 | 5 → 5 | 4 → 4 | 1 |
| 10 | 1 | 20 → 2 | 50 → 5 | 45 → 5 | 10 |
| 100 | 1 | 200 → 2 | 500 → 5 | 450 → 5 | 100 |
| 100 split evenly | 10 | 200 → 20 | 500 → 50 | 450 → 50 | 100 |
| 60, 20, 10, 5, 5 | 5 | 200 → 10 | 500 → 25 | 449 → 25 | 100 |
| 100 | 100 | 200 → 200 | 500 → 500 | 400 → 400 | 100 |

## When sharing hurts

A second test loses exactly one initial POST. All 100 members would qualify. The retry arrives one second later. For a one-second sale it is too late. With individual grants one request misses. In cohorts of ten, ten miss. In a single cohort, **all 100 miss**. For a two-second sale all three recover. This is a controlled single-failure impact test. The chance of losing one message can vary with traffic, endpoint and outage duration. Neither an average cost saving nor the chance of a shared outage follows from these counts.

Before choosing a size, measure how many authorizations actually share a public quote, whether the first retry usually fits the remaining sale and how many misses one failure can cause. Smaller cohorts bound that exposure. Distinct contexts require distinct groups.

## Use the local host

This is an opt-in extension to the [reference lab](../pao/http.py). One trusted host can create a fixed set of 1–1,000 simultaneous local grants with a common deadline and the lab's one merchant, KRW regional quote and public eligibility. The wrapper takes a list of explicitly authorized grants. Each result ID identifies one member in input order. The merchant receives a separate opaque subscription ID and sees the SKU. Neither ceilings nor the list of members travel upstream.

~~~python
from tempfile import TemporaryDirectory
from pao.core import Grant
from pao.demo import offer
from pao.http import Lab

with TemporaryDirectory() as folder, Lab(folder, auto=False) as host:
    host.publish(offer(1))
    first, second = host.watch_group("Q", [
        Grant(700000, approved=True), Grant(650000, approved=True)
    ])
    host.publish(offer(2, 680000))
    host.flush()
    assert [r["sub"] for r in host.agent.receipts()] == [first]
    host.withdraw(second)
    assert host.publish(offer(3, 630000)) == 0
~~~

The [agent store](../pao/core.py) keeps membership separate from transport identities. The group cursor, event identity, all matching inbox entries and completion state commit together. A newer authenticated revision can supersede an in-flight read. The grant and price deadlines are checked again before the batch commits. Completion preserves generic acknowledgment through lease expiry. Withdrawing the last open member revokes locally before requesting upstream removal. A failed remote stop can be retried with the same member ID. Restart revokes abandoned pending groups, and active groups resume through the saved callback port. The [tests](../tests/test_fanout.py) exercise cancellation during a read, partial write rollback, concurrent replay, restart, a newer hint, stock return and exact expiry.

The host has a single quote context. Keep separate merchants, regions, customer-specific eligibility, taxes, shipping classes, account prices and different clocks in isolated contexts. Real multi-tenant authorization, independent host operation, dynamic membership, late joins and device delivery remain field work. The ordinary [profile](../PROFILE.md) continues to describe individual subscriptions.

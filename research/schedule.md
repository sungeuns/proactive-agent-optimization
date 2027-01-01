# One authorized price check at a suggested opening

A merchant can publish a future sale window. A shopper may separately authorize one local recheck during that window. In the [SQLite experiment](../tests/test_schedule.py), three independent processes tried to claim the same due check. Exactly one succeeded. After a restart a fresh merchant read returned a discounted KRW 710,000 against a KRW 700,000 limit. The agent recorded **zero receipts**. A separate positive control at the exact limit recorded one.

Reproduce with Python 3.10+ from the project root. The tests use temporary databases, synthetic offers and controlled clocks. No HTTP server, callback, OS timer or message service runs.

~~~sh
python3 -B -m unittest discover -s tests -p test_schedule.py -v
~~~

## Timing and approval

The pure function `plan(start, end, observed, stop, *, offset=0)` accepts whole Unix seconds from 0 through 2⁵³−1, excluding booleans. It returns `start + offset` only when `observed < start <= start + offset < min(end, stop)`. The opening must still be in the future at observation. A negative delay, a malformed value or a due time at either exclusive end returns `None`.

The [local schedule](../pao/schedule.py) uses the [agent's](../pao/core.py) database and clock. It accepts an active individual price or restock watch. The trusted host binds an exact SKU from that watch and explicitly selects its matching market, `KRW-KR-all-in` or `USD-US-all-in`, in the lab's single merchant context. The agent stores one timer row for that watch.

~~~py
from pao.schedule import Schedule

calendar = Schedule(agent)
# Only after the shopper separately approves this one scheduled read.
calendar.approve(sid, approved=True, market="KRW-KR-all-in", offset=1)
calendar.suggest(sid, sku="Q", market="KRW-KR-all-in",
                 revision=7, start=opening, end=closing)
due = calendar.next_due()
~~~

Seller data never creates permission, selects the local watch ID, changes the delay or sets a private price limit. The host resolves the known merchant, market and subscription before calling the interface. A normal watch and a [disconnect recovery approval](recovery-batch.md) each leave this timer disabled. If the shopper separately authorizes both purposes, the host can spend one scheduled read and one recovery read, in addition to ordinary subscription work. Withdrawing one extra permission leaves the other unchanged.

## Replacement, restart and claim

- A higher schedule revision replaces the previous interval. An opening outside the approved window clears the prior timer. Older revisions and wrong scopes have no effect. Repeating the same revision and interval leaves the timer unchanged.
- A conflicting interval at the same revision, or a malformed interval on a current or newer revision, disarms the timer until a higher valid revision arrives. A higher revision with both `start=None` and `end=None` cancels the suggestion. The shopper can permanently withdraw this extra permission using `calendar.withdraw(sid)`.
- On restart, reconstruct `Schedule` with the same agent database. Ask `next_due()` for the earliest live timer. It can be overdue while the window is still open. A host would arrange any actual wake-up and recompute it after changes. This prototype performs neither polling nor automatic background work.
- At the due time, `calendar.claim()` checks the current watch state, grant expiry and sale end inside a SQLite write transaction. It spends one timer before returning a ticket. No qualifying work returns `None`. Claiming too early leaves the timer pending. Expiry, revocation and prior completion block a claim.

The ticket identifies a fresh read. A schedule revision orders calendar updates only. The ticket's `minimum` is the agent's current offer revision. A host must verify the source and market of the new quote and pass it to the normal decision path. The local test uses the exact SKU from a preselected synthetic merchant.

~~~py
ticket = calendar.claim()
if ticket is not None:
    snapshot = shop.read(ticket.sku)
    decision = agent.decide(ticket.sid, snapshot, ticket.minimum, "local:schedule")
~~~

There is no automatic retry. A crash after claim, a failed read or an unfavorable price spends the one attempt. Cancellation after claim cannot recall an in-flight read. The agent still checks watch revocation, newer offer hints, price, currency, availability and quote expiry at decision time. The suggested interval bounds the read claim. It cannot guarantee checkout accuracy or a user-visible alert. The experiment assumes trustworthy host time and an already verified source of schedule revisions.

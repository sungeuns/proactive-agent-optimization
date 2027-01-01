"""A bounded timer for one trusted local binding. No networking or delivery."""

from .lantern_forecast import need, number, valid_sku

POLICIES = ("fixed", "probe", "wait", "edit", "start", "both")
TOPICS = {"edit": "edit", "start": "start", "both": "start"}


def timer(policy, epoch, observed, hint, used, *, allowed):
    """First call follows enrollment. 'used' counts subsequent public reads."""
    need(policy in POLICIES and type(used) is int and 0 <= used <= 2)
    limit = number(number(epoch) + 14000)
    number(observed)
    if hint is not None:
        number(hint)
    if allowed is not True or used == 2 or observed >= limit:
        return None
    if policy in ("fixed", "start"):
        target = epoch + (6250, 10250)[used]
    else:
        fallback = epoch + 10500
        target = hint + 500 if hint and observed < hint < limit - 500 else fallback
        if policy == "probe" and not used:
            target = min(target, epoch + 4500)
    return target if observed < target < limit else None


def interrupt(policy, sku, epoch, due, used, previous, now, topic, event, *, allowed):
    """Trusted host verifies sender, binding, feed and grant before this call.

    Payload is exactly {sku, seq}. Signals have no price, URL or authority.
    A missing timer cannot be recreated by a signal.
    """
    valid_sku(sku)
    need(policy in POLICIES and type(used) is int and 0 <= used <= 2)
    number(previous)
    number(now)
    limit = number(number(epoch) + 14000)
    if due is not None:
        need(epoch <= number(due) < limit)
    need(type(event) is dict and set(event) == {"sku", "seq"})
    valid_sku(event["sku"])
    seq = number(event["seq"])
    need(seq > 0)
    if (
        allowed is not True
        or due is None
        or used == 2
        or topic not in ("edit", "start")
        or TOPICS.get(policy) != topic
        or not epoch <= now < limit
        or event["sku"] != sku
        or seq <= previous
    ):
        return due if allowed is True and used < 2 and now < limit else None, previous
    if policy == "edit" and used:
        return due, seq
    return min(due, now), seq

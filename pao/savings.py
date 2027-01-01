"""Turn an approved relative drop into one fixed local watch in the research lab."""

from .core import check_offer, integer, require


def ceiling(total, percent):
    """Both amounts are integer currency units, with identical fee scope."""
    require(
        integer(total) and integer(percent) and percent < 100,
        "invalid baseline or percent",
    )
    limit = total * (100 - percent) // 100
    require(limit > 0, "threshold below the smallest supported price")
    return limit


def propose_drop(agent, baseline, callback, *, approved, percent, expires):
    """Capture a specific paid, available total once. Never rebase on a later list price."""
    check_offer(baseline)
    require(
        baseline["stock"] and approved is True, "baseline unavailable or not approved"
    )
    return agent.propose(
        baseline,
        callback,
        approved=approved,
        ceiling=ceiling(baseline["total"], percent),
        kind="price",
        expires=expires,
    )

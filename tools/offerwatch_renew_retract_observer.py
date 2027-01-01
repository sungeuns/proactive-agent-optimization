"""Post-hoc adapter for a trusted local observer, not a screen reader.

Keep event and owner from observation start, plus the product, revision and
amount actually read from the card. Never copy these from a new handle.
"""

from tools import offerwatch_renew_show as show


def seen(path, handle, observation):
    """Reject misrouted reports even if their timestamps fit a new grant."""
    if type(observation) is not dict or set(observation) != {
        "owner",
        "event",
        "card",
        "times",
    }:
        return {"status": "mismatch"}
    try:
        message = handle["message"]
        expected = {
            "owner": handle["owner"],
            "event": handle["event"],
            "card": {k: message[k] for k in ("sku", "total", "revision", "currency")},
        }
    except (KeyError, TypeError, IndexError):
        return {"status": "mismatch"}
    if not show.same({k: observation[k] for k in expected}, expected):
        return {"status": "mismatch"}
    return show.finish(path, handle, observation["times"])

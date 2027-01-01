"""Change only the addition order of the last four anonymous cart checks."""

from unittest.mock import patch

from . import catch_renew_lotbell_store as store

original = store.parse


def parse(raw):
    args = original(raw)
    rows = args["orders"]
    store.need(len(rows) in (1, 9), "Invalid lot check")
    args["orders"] = [(qty, i > 4) for i, qty in enumerate(rows)]
    return args


def baskets(worker, orders, reverse):
    results = []
    for qty, flip in orders:
        value, start, end = store.twin.request(
            worker, {"qty": qty, "reverse": reverse != flip}
        )
        store.need(
            value["qty"] == qty and type(value["valid"]) is bool, "Unexpected cart"
        )
        results.append({**value, "cartStart": start, "cartEnd": end})
    return results


def command(reverse):
    cmd = store.command(reverse)
    name = "optional.catch_renew_lotbell_store"
    store.need(cmd[2].count(name) == 1, "Unexpected isolated shop")
    cmd[2] = cmd[2].replace(name, "optional.catch_renew_lotwake_store")
    return cmd


if __name__ == "__main__":
    with (
        patch.object(store, "parse", parse),
        patch.object(store.twin, "baskets", baskets),
    ):
        store.main()

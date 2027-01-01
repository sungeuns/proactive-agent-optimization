"""Selective confirmation trial. Never create a guest cart if the menu is known."""

import gzip
import sys
from unittest.mock import patch

from . import catch_renew_rulebell_capture as lab
from . import catch_renew_rulebell_store as store
from .catch_renew_cartbell_capture import ROOT, need, old

FILES = (
    "research/catch-renew-rulebell-pick-plan.ko.md",
    "optional/catch_renew_rulebell_pick.py",
)
BASKETS = store.twin.baskets
SELLER = store.seller
LOCAL = lab.local
SOURCES = lab.sources
COMMAND = store.command
CHANNELS = ("html", "api", "selective", "seller")
MODES = ("grid", "first", "repeat")


def sources():
    return SOURCES() | {k: old.lab.digest((ROOT / k).read_bytes()) for k in FILES}


def command(reverse):
    cmd = COMMAND(reverse)
    key = "optional.catch_renew_rulebell_store"
    need(cmd[2].count(key) == 1)
    cmd[2] = cmd[2].replace(key, "optional.catch_renew_rulebell_pick")
    return cmd


def shop():
    # Readers join before the cart stage, and all cart workers join before
    # the next snapshot. A malformed message must end this experiment.
    confirm = None

    def seller(raw):
        nonlocal confirm
        msg = SELLER(raw)
        data = lab.choices.rules.parse(msg.encode())
        verdict = lab.choices.choose(data, list(lab.SKUS), 2, 2, 4000, 388000)
        confirm = verdict["enough"] is None
        return msg

    def baskets(worker, orders, reverse):
        need(type(confirm) is bool)
        if confirm:
            return BASKETS(worker, orders, reverse)
        return [None] * len(orders)

    with (
        patch.object(store, "seller", seller),
        patch.object(store.twin, "baskets", baskets),
    ):
        store.main()


def local(r, key):
    if key != "selective":
        return LOCAL(r, key)
    decision = LOCAL(r, "seller")
    if decision[0] == "unknown":
        need(r["carts"][0] is not None)
        return LOCAL(r, "joint")
    need(r["carts"] == [None])
    return decision


def path(mode):
    need(mode in MODES)
    return ROOT / f"results/measured/catch-renew-rulebell-pick-{mode}.json.gz"


def measure(mode):
    with (
        patch.object(lab, "CHANNELS", CHANNELS),
        patch.object(lab, "local", local),
        patch.object(lab, "sources", sources),
        patch.object(store, "command", command),
    ):
        return lab.measure(mode)


if __name__ == "__main__":
    if sys.argv[1:] in (["--first"], ["--reverse"]):
        shop()
    else:
        for mode in sys.argv[1:]:
            target = path(mode)
            need(not target.exists())
            doc = measure(mode)
            buf = gzip.compress(old.lab.canonical(doc), mtime=0)
            with target.open("xb") as output:
                output.write(buf)
            print("pick", mode, old.lab.digest(buf), flush=True)

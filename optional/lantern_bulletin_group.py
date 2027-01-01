"""Reproducible independent groups, small enough to complete in one local run."""

from unittest.mock import patch

from . import lantern_bulletin_run as run
from .lantern_discovery import sha

GROUPS = ("open-base", "open-extra", "last-base", "last-extra")
PLANS = tuple(
    "research/lantern-bulletin" + part + "-plan.ko.md"
    for part in ("", "-extra", "-repeat")
)


def sources():
    return {
        p: sha(p)
        for p in (
            *PLANS,
            "examples/lantern/bulletins.json",
            "examples/lantern/bulletin-extra.json",
            "examples/lantern/bulletin.php",
            "tools/lantern_bulletin.py",
            "tools/lantern_cart.py",
            "optional/lantern_bulletin.php",
            *(
                "optional/" + m + ".py"
                for m in (
                    "lantern_bulletin_model",
                    "lantern_bulletin_shop",
                    "lantern_bulletin_run",
                    "lantern_cart_http",
                    "lantern_infer",
                    "announcement_model",
                    "intent",
                    "native_display",
                    "woo/runtime",
                    "woo/turns_batch",
                    "woo/quote_http",
                )
            ),
            "optional/woo/fixture.php",
            "optional/woo/turns_batch.php",
            "optional/woo/bootstrap.php",
            "optional/lantern_cart.php",
            "optional/lantern_bulletin_group.py",
        )
    }


def pairs(group):
    run.require(group in GROUPS, "Unknown group")
    mode, suffix = group.split("-")
    return [
        (case, kind)
        for case, kind in run.pairs(mode)
        if ((case["family"] == "extra" or kind != "sale") == (suffix == "extra"))
    ]


def measure(group):
    selected = pairs(group)
    start = sources()
    with patch.object(run, "pairs", return_value=selected):
        result = run.run(group.split("-")[0])
    run.require(sources() == start, "Source drift")
    return {"sources": start, "group": group, "measurement": result}

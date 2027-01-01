"""Measure WooCommerce post-save collection within the original CLI process."""

import json
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import switch_store as shop

MODES = ("full", "terms")
EDITS = ("move", "other", "rate", "none")
EVENTS = ("woocommerce_update_product", "updated_option")


def _hook():
    source = shop._hook()
    _, marker, body = source.partition("],true))")
    include = (
        "require " + json.dumps(str(Path(shop.__file__).with_suffix(".php"))) + ";"
    )
    own = "require " + json.dumps(str(Path(__file__).with_suffix(".php"))) + ";"
    require(marker and body.count(include) == 1)
    return (
        "if (in_array($role,['switch_inline','switch_missed'"
        + marker
        + body.replace(include, own)
    )


@contextmanager
def store():
    lab = shop.sparse.zone_store.fold_store.tray.bounds_store.lab
    with patch.object(lab, "HOOK", _hook() + lab.HOOK), shop.store() as state:
        yield state


def _change(ask, role, mode, *, missed):
    require(type(role) is str and role in EDITS and type(mode) is str and mode in MODES)
    result = ask("switch_missed" if missed else "switch_inline", edit=role, mode=mode)
    required = {"events", "readMs", "data", "savedAt"}
    require(
        type(result) is dict and set(result) in (required, required | {"readFailed"})
    )
    require(type(result["savedAt"]) is int and result["savedAt"] > 0)
    events, ms, data = result["events"], result["readMs"], result["data"]
    require(
        type(events) is list and all(e in EVENTS for e in events) and type(ms) is int
    )
    if "readFailed" in result:
        require(events and ms > 0 and data is None and result["readFailed"] is True)
        return result
    if not events:
        require(ms == 0 and data is None)
        return result
    require(ms > 0 and type(data) is dict and set(data) == {"items", "zones"})
    require(data["zones"] == {"default": [301, 301, 20000], "63122": [301, 0, 20000]})
    rows = data["items"]
    require(type(rows) is list and len(rows) == 100)
    for i, row in enumerate(rows):
        require(
            type(row) is list
            and len(row) == (4 if mode == "full" else 2)
            and row[0] == shop.SKUS[i]
            and type(row[-1]) is bool
        )
        if mode == "full":
            require(row[1:3] in ([str(9700 + i), "11000"], [None, None]))
    return result


def change(ask, role, mode):
    return _change(ask, role, mode, missed=False)


def taxonomy_change(ask, mode):
    """Control using WordPress term assignment without product save."""
    return _change(ask, "move", mode, missed=True)

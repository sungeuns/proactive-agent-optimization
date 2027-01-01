"""Two Korean delivery zones in a private WooCommerce test store."""

import json
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import fare_store, fold_store, meter_probe

SKUS = tuple(f"A{i}" for i in range(5))
POSTCODES = ("04524", "63122")
DEFAULT = (3000, 100000)
SPECIAL = (6000, 100000)


def _rule(pair):
    require(isinstance(pair, (tuple, list)) and len(pair) == 2)
    require(all(type(n) is int and 0 <= n < 10**9 for n in pair))
    return {"fee": pair[0], "threshold": pair[1]}


def _check(zones):
    require(type(zones) is dict and set(zones) == {"default", "63122"})
    for terms in zones.values():
        require(type(terms) is dict and set(terms) == {"fee", "threshold"})
        _rule([terms["fee"], terms["threshold"]])
    return zones


def set_terms(ask, default, special):
    """Write two (flat fee, free minimum) pairs, then verify the saved settings."""
    zones = {"default": _rule(default), "63122": _rule(special)}
    saved = _check(ask("zone_set", zones=zones))
    require(saved == zones)
    return saved


def policy(ask):
    return _check(ask("zone_policy"))


@contextmanager
def store():
    """Yield (ask, ids, cli). The original one-zone WP-CLI must reject this shop."""
    lab = fold_store.tray.bounds_store.lab
    hook = (
        "if (in_array($role,['zone_setup','zone_set','zone_policy','zone_snapshot','zone_quote'],true)) { require "
        + json.dumps(str(Path(__file__).with_suffix(".php")))
        + "; exit(1); }\n"
    )
    with patch.object(lab, "HOOK", hook + lab.HOOK), fold_store.store() as shop:
        ask, _, _ = shop
        require(ask("zone_setup") == {"created": True})
        set_terms(ask, DEFAULT, SPECIAL)
        yield shop


def export(cli, numbers, *, reject=False):
    """Invoke the two-zone seller script using this lab's private WP-CLI."""
    with patch.object(meter_probe, "SCRIPT", meter_probe.SCRIPT.with_name("zone.php")):
        return cli(numbers, reject=reject)


def snapshot(ask):
    """Public A0..A4 store fields and both policies in one CLI invocation."""
    result = ask("zone_snapshot")
    require(type(result) is dict and set(result) == {"zones", "products"})
    _check(result["zones"])
    rows = result["products"]
    require(type(rows) is list and len(rows) == len(SKUS))
    for i, row in enumerate(rows):
        require(
            type(row) is dict and row.get("sku") == SKUS[i] and row.get("id") == 10 + i
        )
    return result


def quote(ask, skus, postcode):
    """Independent guest quotes at one of the two approved fixture addresses."""
    require(type(postcode) is str and postcode in POSTCODES)
    require(isinstance(skus, (tuple, list)) and all(s in SKUS for s in skus))

    def query(_role, **kwargs):
        return ask("zone_quote", postcode=postcode, **kwargs)

    return fare_store.quote(query, skus)


def begin(ask, until_ms):
    return fold_store.begin(ask, until_ms)


def finish(ask, until_ms):
    return fold_store.finish(ask, until_ms)

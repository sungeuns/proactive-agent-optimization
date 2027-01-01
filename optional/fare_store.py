"""Local, single-unit, guest checkout evidence and independent shipping policy reads."""

import json
import re
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import fold_store


@contextmanager
def store():
    """Extend only the disposable CLI lab with two read operations."""
    lab = fold_store.tray.bounds_store.lab
    hook = (
        "if (in_array($role,['fare_quote','fare_policy'],true)) { require "
        + json.dumps(str(Path(__file__).with_suffix(".php")))
        + "; exit(1); }\n"
    )
    with patch.object(lab, "HOOK", hook + lab.HOOK), fold_store.store() as shop:
        yield shop


def policy(ask):
    result = ask("fare_policy")
    require(
        type(result) is dict
        and set(result) == {"fee", "threshold"}
        and all(type(n) is int and 0 <= n < 10**12 for n in result.values()),
        "Cannot confirm the Korean guest shipping policy.",
    )
    return result


def quote(ask, skus):
    """Keep SKU order. The fourth column comes from Store API total_shipping."""
    require(isinstance(skus, (list, tuple)) and 1 <= len(skus) <= 25)
    require(
        all(type(k) is str and k in fold_store.tray.SKUS for k in skus)
        and len(set(skus)) == len(skus)
    )
    rows = ask("fare_quote", skus=list(skus))
    require(type(rows) is list and len(rows) == len(skus))
    for sku, row in zip(skus, rows, strict=True):
        require(type(row) is list and len(row) == 4 and row[0] == sku)
        if row[1:] == [None, None, None]:
            continue
        _, price, total, shipping = row
        require(
            all(
                type(n) is str and re.fullmatch(r"(?:0|[1-9][0-9]{0,11})", n)
                for n in (price, total, shipping)
            )
            and int(price) > 0
            and int(price) + int(shipping) == int(total)
        )
    return rows

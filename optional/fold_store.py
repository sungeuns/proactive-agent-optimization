"""Start and end a real sale in a disposable, CLI-only Tray store."""

import json
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import tray_store as tray


@contextmanager
def store():
    lab = tray.bounds_store.lab
    hook = (
        "if (in_array($role,['fold_begin','fold_finish'],true)) { require "
        + json.dumps(str(Path(__file__).with_suffix(".php")))
        + "; exit(1); }\n"
    )
    with patch.object(lab, "HOOK", hook + lab.HOOK), tray.store() as shop:
        yield shop


def _change(ask, role, until_ms):
    require(type(until_ms) is int and until_ms > 0 and until_ms % 1000 == 0)
    result = ask(role, until=until_ms)
    require(result == {"until": until_ms, "count": len(tray.SKUS)})
    return result


def begin(ask, until_ms):
    """Publish the fixture discounts until the exclusive Unix millisecond bound."""
    return _change(ask, "fold_begin", until_ms)


def finish(ask, until_ms):
    """Run WooCommerce's sale scheduler after the deadline and verify regular prices."""
    return _change(ask, "fold_finish", until_ms)

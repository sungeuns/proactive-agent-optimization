"""Additional strong controls on the same fixture in a fresh WooCommerce store."""

import sys
import tempfile
from unittest.mock import patch

from . import lantern_rollcall_run as run
from .lantern_forecast_trial import canonical
from .lantern_rollcall_run import ACTIVE, PRIOR, base, need, recorded

ROUTE = """
if ($role==='rollcall_bulk') {require __DIR__.'/../lantern_rollcall_bulk.php';exit(1);}
"""


def sources():
    return run.sources() | {
        p: base.digest((base.ROOT / p).read_bytes())
        for p in (
            "research/lantern-rollcall-bulk-plan.ko.md",
            "optional/lantern_rollcall_bulk.php",
            "optional/lantern_rollcall_bulk.py",
        )
    }


def adjacent(t):
    return [s for s in ACTIVE if PRIOR.index(s) in (t, (t + 1) % 26)]


def repeat(smoke=False):
    signature = sources()
    original = run.trial

    def exercise(ask, *args):
        boards = []
        used = {"batch": set(), "spread": set()}

        def select(mode, t):
            if mode == "prior":
                return adjacent(t)
            if mode == "batch":
                need(len(boards) == t)
                boards.append(recorded(ask, "rollcall_bulk"))
            rows = boards[t][1][mode]["rows"]
            choices = sorted(
                {r["sku"] for r in rows if r["on_sale"] and r["sku"] in ACTIVE}
                - used[mode]
            )
            used[mode].update(choices)
            return choices

        with patch.object(run, "blind", select):
            data = original(ask, *args)
        return dict(data, bulk=boards)

    with (
        patch.object(run, "trial", exercise),
        patch.object(run, "ROUTE", ROUTE + run.ROUTE),
    ):
        doc = run.run(smoke)
    need(signature == sources())
    return dict(doc, sources=signature, writer="rollcall_bulk")


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--smoke"]))
    doc = repeat(bool(sys.argv[1:]))
    with tempfile.NamedTemporaryFile(
        prefix="ow-bulk-", suffix=".json", delete=False
    ) as f:
        f.write(canonical(doc))
        print(f.name)

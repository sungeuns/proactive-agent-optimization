"""Fresh WooCommerce comparison when the last group is smaller than the threshold."""

import json
import sys
from contextlib import contextmanager
from unittest.mock import patch

from tools import offerwatch_catch_pool_round as policy

from . import catch_pool_wave as previous

bench, w, need = previous.bench, previous.w, previous.need
FILE = bench.FILE.with_name("catch-pool-round.json")
PLAN = previous.live.ROOT / "research/catch-pool-round-plan.ko.md"
ORDER = [(n, m) for n in (10, 11, 21, 99, 100) for m in ("fixed", "remaining")]
CASES = ORDER + ORDER[::-1]


def pins():
    return {
        "prior": previous.pins(),
        "files": [
            bench.batch.prev.trial.digest(f) for f in (PLAN, __file__, policy.__file__)
        ],
    }


async def run(site, ids, path, n, method):
    if method == "fixed":
        row = await previous.run(site, ids, path, n, "n10")
    else:

        class Selected(policy.RoundGroup):
            def __init__(self, *a, **kw):
                super().__init__(*a, release_at=10, expected=n, **kw)

        with patch.object(bench.pool, "PublicGroup", Selected):
            row = await previous.base_run(site, ids, path, n, 500)
    return row | {"mode": method}


@contextmanager
def harness():
    with (
        patch.object(bench, "CASES", CASES),
        patch.object(bench, "sources", pins),
        patch.object(bench, "run", run),
    ):
        yield


def verify(doc):
    with harness():
        return bench.verify(doc)


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--measure"], ["--replay"]))
    if sys.argv[1:]:
        with harness():
            doc = bench.measure()
        verify(doc)
        if sys.argv[1] == "--measure":
            with FILE.open("x") as out:
                print(w.encode(doc), file=out)
    else:
        doc = json.loads(FILE.read_bytes())
    print(w.encode(verify(doc)))

"""Second, separately measured WooCommerce trial. Reuse the same device and quote harness."""

import json
import sys
from contextlib import contextmanager
from unittest.mock import patch

from tools import offerwatch_catch_pool_wave as policy

from . import catch_pool_shop as bench

live, w, need = bench.live, bench.w, bench.need
FILE = bench.FILE.with_name("catch-pool-wave.json")
PLAN = live.ROOT / "research/catch-pool-wave-plan.ko.md"
ORDER = [(n, m) for n in (1, 10, 100) for m in (0, 180, 500, "n8", "n10", "n12")]
CASES = ORDER + ORDER[::-1]
base_run = bench.run
base_pins = bench.sources


def pins():
    return {
        "prior": base_pins(),
        "trial": [
            bench.batch.prev.trial.digest(p) for p in (policy.__file__, __file__, PLAN)
        ],
    }


async def run(site, ids, path, n, method):
    if type(method) is int:
        return await base_run(site, ids, path, n, method)
    bound = min(n, int(method[1:]))

    class Selected(policy.ReadyGroup):
        def __init__(self, *a, **kw):
            super().__init__(*a, release_at=bound, **kw)

    with patch.object(bench.pool, "PublicGroup", Selected):
        row = await base_run(site, ids, path, n, 500)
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


def main():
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


if __name__ == "__main__":
    main()

"""Re-run each publication on a distinct wall-clock second."""

import sys
import tempfile
import time
from unittest.mock import patch

from . import lantern_terms_import as first
from .lantern_terms_import import ALL, ARMS, base, canonical, lab, need

old = first.driver


def sources():
    return first.sources() | {
        p: base.digest((base.ROOT / p).read_bytes())
        for p in (
            "research/lantern-terms-spacing-plan.ko.md",
            "optional/lantern_terms_spacing.py",
        )
    }


def driver():
    target = b"'unit'=>(int)$price->scraped_price"
    need(old().count(target) == 1)
    return old().replace(target, b"'created'=>$price->created_at->timestamp," + target)


def by_phase(app, _):
    info = lab.exchange(app, first.configs())
    rows = []
    for t in range(3):
        if t:
            time.sleep(1.1)
        for s in ALL:
            for k in ARMS:
                rows.append(lab.exchange(app, [k + "-" + s, first.html(k, s, t)]))
    return {"setup": info, "rows": rows}


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"])
    sig = sources()
    with (
        patch.object(first, "driver", driver),
        patch.object(first, "measure", by_phase),
    ):
        data = first.collect()
    need(sig == sources())
    data.update(sources=sig, writer="terms-spacing")
    with tempfile.NamedTemporaryFile(
        prefix="ow-terms-spacing-", suffix=".json", delete=False
    ) as f:
        f.write(canonical(data))
        print(f.name)

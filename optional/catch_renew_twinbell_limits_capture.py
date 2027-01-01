"""Challenge a fixed fallback with new stock levels and an optional quantity filter."""

import gzip
import json
import sys
from itertools import product
from unittest.mock import patch

from . import catch_renew_twinbell_capture as lab
from . import catch_renew_twinbell_store as store

FILES = (
    "research/catch-renew-twinbell-limits-plan.ko.md",
    "optional/catch_renew_twinbell_limits_capture.py",
    "optional/catch_renew_twinbell_audit.py",
    "optional/catch_renew_twinbell.py",
    "tools/offerwatch_renew_twinbell_choices.py",
)
MODES = ("open", "capped")
ORIGINAL = store.prepare


def prepare(home):
    ORIGINAL(home)
    file = home / "quiet.php"
    source = file.read_text()
    key = "if ($input['op']==='cb_worker' && str_starts_with($input['mode'],'tb_')) {"
    lab.need(source.count(key) == 1)
    hook = "add_filter('woocommerce_store_api_product_quantity_maximum',static fn($n)=>min(2,$n));"
    file.write_text(source.replace(key, key + "\n    " + hook))


def plan():
    return [
        lab.scenario(pool, n, (a, b), 96000, lab.BOTH)
        for n in (5, 6, 7)
        for pool in lab.POOLS
        for a, b in product(range(n + 1), repeat=2)
        if pool != "shared" or a + b <= n
    ]


def sources():
    return lab.sources() | {
        k: lab.old.lab.digest((lab.ROOT / k).read_bytes()) for k in FILES
    }


def path(mode):
    lab.need(mode in MODES)
    return lab.ROOT / f"results/measured/catch-renew-twinbell-limits-{mode}.json.gz"


def run(mode):
    snapshot = sources()
    cmd = store.command(False)
    if mode == "capped":
        key = "optional.catch_renew_twinbell_store"
        lab.need(cmd[2].count(key) == 1)
        cmd[2] = cmd[2].replace(key, "optional.catch_renew_twinbell_limits_capture")
    rows = []
    with lab.launch(cmd, {"PATH": "/usr/bin:/bin"}) as child:
        setup = lab.trial.read(child)
        lab.need(setup["ready"] and not setup["reverse"])
        for i, request in enumerate(plan(), 1):
            child.stdin.write((json.dumps(request) + "\n").encode())
            child.stdin.flush()
            record = lab.trial.read(child)
            rows.append({"request": request, "store": record})
            if i == 1 or i % 100 == 0:
                print(mode, i, record["seller"]["relation"], flush=True)
        child.stdin.write(b"close\n")
        child.stdin.flush()
        close = lab.trial.read(child)
    lab.old.exact(snapshot, sources())
    return {
        "mode": mode,
        "sources": snapshot,
        "setup": setup,
        "rows": rows,
        "close": close,
    }


if __name__ == "__main__":
    if sys.argv[1:] == ["--first"]:
        with patch.object(store, "prepare", prepare):
            store.main()
    else:
        for label in sys.argv[1:]:
            target = path(label)
            lab.need(not target.exists())
            buf = gzip.compress(lab.old.lab.canonical(run(label)), mtime=0)
            with target.open("xb") as fp:
                fp.write(buf)
            print(label, lab.old.lab.digest(buf), flush=True)

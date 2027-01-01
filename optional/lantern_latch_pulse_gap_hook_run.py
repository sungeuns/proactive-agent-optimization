"""Record product and shipping callbacks only inside a disposable Woo CLI process."""

import sys
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from . import lantern_latch_pulse_gap_live_run as live
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

shop, old, rec = live.base, live.old, live.rec
STEM = "lantern-latch-pulse-gap-hook"
FILE = ROOT / "results/measured" / f"{STEM}.json"
PLAN = f"research/{STEM}-plan.ko.md"
PLAN_SHA = "1264351fe5ee1d8d51e5fc26c7eb27cf83f2ffb6aaebe17e9a1daf0d9bf0689d"
PHP = ROOT / "optional/lantern_latch_pulse_gap_hook_shop.php"
MODES = ("opening", "drop", "unchanged", "restore", "resume", "fee_up", "fee_back")
WINDOWS = {
    "drop": (0, 1),
    "unchanged": (1, 2),
    "return": (2, 4),
    "fee_up": (4, 5),
    "fee_return": (4, 6),
}


def sources():
    need(digest((ROOT / PLAN).read_bytes()) == PLAN_SHA)
    return live.sources() | {
        key: digest((ROOT / key).read_bytes())
        for key in (
            PLAN,
            str(PHP.relative_to(ROOT)),
            "optional/lantern_latch_pulse_gap_hook_run.py",
        )
    }


def measure():
    sig = sources()
    rows = []
    with old.lab.isolated() as site, ThreadPoolExecutor(2) as workers:
        before = old.command(site, old.COUNT)
        first = rec(shop.call, site, "edit", "new", *shop.H, *shop.NORMAL)
        with patch.object(shop, "PHP", PHP):
            for index, mode in enumerate(MODES):
                if index:
                    old.until((old.now() // 1000 + 1) * 1000 + 10)
                edit = rec(shop.call, site, mode) if index else first
                row = {"mode": mode, "edit": edit, "carts": shop.quotes(site, workers)}
                if any(end == index for _, end in WINDOWS.values()):
                    row["latest"] = rec(shop.call, site, "latest")
                rows.append(row)
                print(
                    mode,
                    len(edit[1].get("products", [])),
                    len(edit[1].get("shipping", [])),
                    [v[1]["total"] for v in row["carts"].values()],
                    flush=True,
                )
        after = old.command(site, old.COUNT)
        need(before == after and not after["orders"])
    need(sig == sources())
    return {"sources": sig, "rows": rows, "before": before, "after": after}


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(measure())
    with FILE.open("xb") as stream:
        stream.write(raw)
    print(len(raw), digest(raw))

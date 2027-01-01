"""Opt-in crossed unit price, shipping and expiry checks on disposable guest carts."""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from unittest.mock import patch

from . import lantern_latch_pulse_gap_window_overlap_shop_run as lab
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

base, old, rec = lab.base, lab.old, lab.rec
FILE = lab.FILE.with_name(lab.STEM + "-terms.json")
PLAN = lab.PLAN.replace("-plan.", "-terms-plan.")
PLAN_SHA = "8a398a96b46c644f3f29af8d2d92527072fbaef4d64e53e6890691d9fe7d3673"
CASES = list(product((95000, 94000), (4000, 5000, 6000), (0, 1000)))


def fixture(fee, extra):
    need(fee in (4000, 5000, 6000) and extra in (0, 1000))
    raw = lab.php()
    marker = b"        if (in_array($mode, ['extend','restore','stock'], true)) {"
    for match, rep in [
        (
            marker,
            b"        ow_pulse_check($mode === 'new' && $id>0);\n"
            b"        [, , , $end, $start, ] = ow_pulse_item($sku);\n"
            b"        $from = $start; $to = $end + "
            + str(extra).encode()
            + b";\n"
            + marker,
        ),
        (b"'cost'=>'4000'", f"'cost'=>'{fee}'".encode()),
        (b"['price'] === '4000'", f"['price'] === '{fee}'".encode()),
    ]:
        need(raw.count(match) == 1)
        raw = raw.replace(match, rep)
    return raw


def sources():
    need(digest((ROOT / PLAN).read_bytes()) == PLAN_SHA)
    file = lab.SCRIPT.with_name(lab.SCRIPT.stem + "_terms_run.py")
    return {
        PLAN: PLAN_SHA,
        str(file.relative_to(ROOT)): digest(file.read_bytes()),
        "baseline": digest(canonical(lab.sources())),
        "variants": digest(b"".join(fixture(fee, extra) for _, fee, extra in CASES)),
    }


def collect(site, workers, path, amount):
    with patch.object(base, "PHP", path):
        edit = rec(base.call, site, "edit", "new", amount, amount, *base.NORMAL)
        carts = base.quotes(site, workers)
    return {"edit": edit, "carts": carts}


def measure():
    runtime = old.lab.shop.rt
    bootstrap = runtime.store

    def uncached(*args, **kwargs):
        return bootstrap(*args, **(kwargs | {"bytecode": False}))

    doc = {"sources": sources(), "cases": []}
    with (
        patch.object(runtime, "store", uncached),
        old.lab.isolated() as site,
        ThreadPoolExecutor(2) as workers,
    ):
        doc["before"] = old.command(site, old.COUNT)
        regular = site.dir / "opening.php"
        regular.write_bytes(lab.php())
        for index, (amount, fee, extra) in enumerate(CASES + CASES[::-1]):
            path = site.dir / f"change-{index}.php"
            path.write_bytes(fixture(fee, extra))
            opening = collect(site, workers, regular, 99000)
            original = opening["edit"][1]
            observed = original["at"] // 1000
            ticket = lab.watch.view(
                "review",
                total=opening["carts"][lab.SKU][1]["total"],
                over_at=observed - 1,
                observed=observed,
            )
            # The base PHP fixture subtracts a fixed 4,000 from its unit input.
            closing = collect(site, workers, path, amount + 4000)
            now = old.now()
            status = lab.gate.check(
                ticket,
                closing["carts"][lab.SKU][1],
                sku=lab.SKU,
                cap=lab.CAP,
                observed=observed,
                sale=original["until"],
                firm=now + 5000,
                now=now,
                consent=True,
            )
            doc["cases"].append(
                {"opening": opening, "closing": closing, "now": now, "status": status}
            )
            print(index + 1, amount, fee, extra, status, flush=True)
        doc["after"] = old.command(site, old.COUNT)
    need(
        doc["before"] == doc["after"]
        and doc["before"]["orders"] == 0
        and doc["sources"] == sources()
    )
    return doc


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(measure())
    json.loads(raw)
    with FILE.open("xb") as f:
        f.write(raw)
    print(len(raw), digest(raw))

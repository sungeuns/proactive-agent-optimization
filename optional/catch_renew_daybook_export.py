"""Compare actual WooCommerce product exports with catalog and guest observations."""

import json
import sys
from datetime import date, timedelta

from tools import offerwatch_renew_daybook as book
from tools import offerwatch_renew_daybook_adjust as adjust
from tools import offerwatch_renew_daybook_woo as woo

from . import catch_renew_daybook as http
from . import catch_renew_daybook_cases as plan
from . import catch_renew_daybook_export_capture as capture
from .catch_renew_dispatch import need, sha
from .catch_renew_shelfstart_woo import same

PINS = {
    "first": "312d059af511cf40b49ce1712e4a70834a78625880248ece14f996b6975388e0",
    "repeat": "35d20e309f1b0fc8b3364a0b41e46a6cd223a54f507b722d0b56375354feb9a2",
}
OUT = capture.path("first").with_name("catch-renew-daybook-export.json")
SAMPLE = capture.ROOT / "examples/renew-daybook/woo.csv"


def read(mode):
    raw = capture.path(mode).read_bytes()
    need(sha(raw) == PINS[mode])
    data = json.loads(raw)
    need(data["mode"] == mode and data["sources"] == capture.sources())
    return data["shop"]


def review(s, mode):
    http.prev.wc.validate_install(s)
    need(list(s["catalog"]) == plan.SKUS and len(set(s["catalog"].values())) == 12)
    need(len(s["panels"]) == 8)
    metrics = iter(s["metrics"])
    totals = {k: [] for k in plan.SKUS}
    clock = s["public"]["at"] * http.MS
    mismatches = []
    files = []
    joined = [book.HEADER]
    corrected = [book.HEADER]
    for j, p in enumerate(s["panels"]):
        u, e, public = p["update"], p["export"], p["public"]
        need(clock // http.MS <= u["before"] <= u["after"] <= e["at"] <= public["at"])
        expected = plan.prices(j)
        same(u["saved"], expected, "changes")
        same(u["rule"], ["RP-12", plan.ZONE, 6000] if j < 7 else [], "charge")
        clock = public["at"] * http.MS
        raw = e["csv"].encode()
        need(e["bytes"] == len(raw) and e["sha256"] == sha(raw))
        if mode == "first" and j == 0:
            need(SAMPLE.read_bytes() == raw)
        d = date(2026, 12, 23) + timedelta(days=j)
        flat = public["rates"][plan.ZONE]
        need(flat == 4000)
        daily, summary = woo.convert(raw, "Demo", plan.ZONE, d.isoformat(), flat)
        need(
            summary["input"] == summary["converted"] == 20
            and summary["unmanaged"] == 12
        )
        scope, days = book.parse(daily)
        need(scope == ("Demo", plan.ZONE) and list(days) == [d.toordinal()])
        observed = days[d.toordinal()]
        # Use only the shop's current rule, before inspecting any guest total.
        fees = [adjust.HEADER]
        for key in observed:
            rule = u["rule"]
            amount = rule[2] if rule[:2] == [key, plan.ZONE] else 0
            fees.append(f"{d},Demo,{key},{plan.ZONE},{amount}")
        raw_fees = ("\n".join(fees) + "\n").encode()
        if mode == "first" and j == 0:
            need(SAMPLE.with_name("extras.csv").read_bytes() == raw_fees)
        fixed = adjust.adjust(daily, raw_fees, str(d))
        delivered = book.parse(fixed)[1][d.toordinal()]
        corrected.extend(fixed.decode().splitlines()[1:])
        joined.extend(daily.decode().splitlines()[1:])
        files.append({"day": str(d), "sha256": sha(raw), "bytes": len(raw), **summary})
        order = plan.SKUS if mode == "first" else plan.SKUS[::-1]
        need(list(p["carts"]) == order)
        for sku in order:
            unit = expected[sku]
            same(public["items"][sku], [s["catalog"][sku], unit, True, True], "catalog")
            need(public["held"][sku] == 0 and observed[sku] == unit + flat)
            t, end, entry = p["carts"][sku]
            need(clock <= t and end - t >= entry["ns"] and entry["arm"] == "one")
            shipping = flat + 6000 * (j < 7 and sku == "RP-12")
            same(
                entry["bill"],
                {
                    "unit": unit,
                    "shipping": shipping,
                    "fee": 0,
                    "total": unit + shipping,
                    "status": 201,
                },
                "cart",
            )
            http.prev.wc.audit_trace(entry, [["POST", "lab-quote", 200]], 0, metrics)
            total = entry["bill"]["total"]
            need(delivered[sku] == total)
            totals[sku].append(total)
            if observed[sku] != total:
                mismatches.append([str(d), sku, observed[sku], total])
            clock = end
    need(next(metrics, None) is None)
    scored = book.exercise(("\n".join(joined) + "\n").encode(), 100000, 5000)
    candidates = [
        sku for sku, status, _ in scored if sku in plan.SKUS and status == "candidate"
    ]
    eligible = [
        k
        for k, v in totals.items()
        if v[-1] <= 100000
        and v[-2] > 100000
        and sum(x >= v[-1] + 5000 for x in v[:-1]) >= 5
    ]
    scored = book.exercise(("\n".join(corrected) + "\n").encode(), 100000, 5000)
    fixed_candidates = [
        k for k, status, _ in scored if k in plan.SKUS and status == "candidate"
    ]
    same(fixed_candidates, eligible, "surcharges")
    return {
        "store": mode,
        "adjustedMatches": 96,
        "adjustedCandidates": fixed_candidates,
        "files": files,
        "matched": 96 - len(mismatches),
        "different": mismatches,
        "eligible": eligible,
        "candidates": candidates,
        "missed": sorted(set(eligible) - set(candidates)),
        "incorrect": sorted(set(candidates) - set(eligible)),
    }


def payload():
    runs = [review(read(m), m) for m in PINS]
    return {
        "pins": PINS,
        "runs": runs,
        "matched": sum(x["matched"] for x in runs),
        "pairs": 192,
        **{
            k: sum(len(x[k]) for x in runs)
            for k in ("eligible", "candidates", "missed", "incorrect")
        },
    }


def main():
    result = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(result, indent=2) + "\n")
    same(json.loads(OUT.read_bytes()), result, "native export")
    print("export", {k: v for k, v in result.items() if type(v) is int})


if __name__ == "__main__":
    main()

"""Exercise all blinded merchant batches in private WooCommerce stores, without people."""

import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from pilot.merchant_cases import generate
from tools.pack_woo import ZIP

from .dates import ZONES, shift, utc
from .preflight import REPORT as PREFLIGHT
from .preflight import TITLE, boundary, classify, rendered, require

REPORT = PREFLIGHT.with_name("woo-merchant-rehearsal.json")
# Public reproducibility seed. Never use this one in a blinded field study.
SEED = "71" * 32
MIX = {
    "match": 80,
    "shifted": 8,
    "start_only": 4,
    "end_only": 4,
    "both": 2,
    "missing": 2,
}


def read(path):
    with path.open(encoding="ascii", newline="") as src:
        return list(csv.DictReader(src, strict=True))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inspect_storage(key, snapshot):
    """Derive the answer from fresh WooCommerce reads, independently of the key."""
    require(len(key) == len(snapshot) == 100, "Incomplete SKU panel")
    require([row["SKU"] for row in key] == list(snapshot), "Unexpected SKU order")
    mix = Counter()
    urgent = []
    for row in key:
        sku = row["SKU"]
        first, last = row["planned_start"], row["planned_end"]
        item = snapshot[sku]
        if item is None:
            a, b, cause, disjoint = "", "", "missing", ""
        else:
            terms = item["terms"]
            require(
                terms["status"] == "draft"
                and terms["sku"] == terms["name"] == sku
                and terms["regular_price"] == "900000"
                and terms["sale_price"] == "700000",
                "Unexpected saved draft",
            )
            a, b = item["dates"]
            require(a and b and a < b, "Incomplete sale interval")
            category = classify([shift(a, first), shift(b, last)])
            cause = {
                "equal": "match",
                "same_shift": "shifted",
                "both_distinct": "both",
            }.get(category, category)
            disjoint = "1" if max(a, first) > min(b, last) else "0"
            if disjoint == "1":
                urgent.append(sku)
        require(
            [a, b, cause, disjoint]
            == [row[k] for k in ("seeded_start", "seeded_end", "cause", "disjoint")],
            "Answer key disagrees with stored values",
        )
        mix[cause] += 1
    require(mix == MIX and len(urgent) == 2, "Wrong rehearsal mix")
    return urgent


def panel(request, plan, key, urgent, denied=None):
    """Match both displayed cells and priority banner, including a restricted recheck."""
    reply = request(
        "preflight", op="render", csv=plan, actor="manager", ko=True, denied_sku=denied
    )
    rows = rendered(reply, [row["SKU"] for row in key])
    visible = [sku for sku in urgent if sku != denied]
    require(
        "<div>" + ", ".join(visible) + "</div>" in reply["html"]
        and f"먼저 확인할 상품 {len(visible)}개" in reply["html"],
        "Incorrect priority list",
    )
    for row in key:
        sku = row["SKU"]
        first, last = row["planned_start"], row["planned_end"]
        if sku == denied or row["cause"] == "missing":
            expected = ("unavailable", [], first + "—", last + "—")
        else:
            flags = ["unpublished"] + (["disjoint"] if sku in visible else [])
            expected = (
                "match" if row["cause"] == "match" else "different",
                flags,
                boundary(first, row["seeded_start"], ko=True),
                boundary(last, row["seeded_end"], ko=True),
            )
        require(
            rows[sku] == expected, "Unexpected date, flag, or saved field disclosure"
        )
    return rows


def controls(key, zone):
    """Project saved timestamps, after verification, to four comparison rules."""
    tz = ZoneInfo(zone)
    hits = {rule: [] for rule in ("local_dates", "duration", "utc_pair", "disjoint")}
    for i, row in enumerate(key, 1):
        if row["cause"] == "missing":
            for name in ("local_dates", "duration", "utc_pair"):
                hits[name].append(i)
            continue
        p, q, a, b = (
            utc(row[k])
            for k in (
                "planned_start",
                "planned_end",
                "seeded_start",
                "seeded_end",
            )
        )
        x, y, u, v = (t.astimezone(tz).date() for t in (p, q, a, b))
        if (x, y) != (u, v):
            hits["local_dates"].append(i)
        if q - p != b - a:
            hits["duration"].append(i)
        if (p, q) != (a, b):
            hits["utc_pair"].append(i)
        if q < a or b < p:
            hits["disjoint"].append(i)
    return hits


def project(snapshot):
    # Reverse the observed order. A correct comparison must join by SKU.
    saved = {
        sku: item["dates"]
        for sku, item in reversed(snapshot.items())
        if item is not None
    }
    lines = [",".join([sku, *dates]) for sku, dates in saved.items()]
    return saved, "\n".join([TITLE, *lines]) + "\n"


def csv_control(plan, snapshot, key):
    """Check the install-free comparison on observed rows, including explicit absences."""
    from pilot.merchant_join import compare

    _, saved = project(snapshot)
    missing = tuple(i for i, row in enumerate(snapshot.values(), 1) if row is None)
    report = compare(
        plan.encode("ascii"),
        saved.encode("ascii"),
        observed_rows=len(snapshot),
        missing_rows=missing,
    )
    require(report["checked_rows"] == 100, "Incomplete observer CSV check")
    expected = [
        {
            "plan_row": i,
            "cause": row["cause"],
            "disjoint": None if not row["disjoint"] else row["disjoint"] == "1",
        }
        for i, row in enumerate(key, 1)
        if row["cause"] != "match"
    ]
    require(
        report["issues"] == expected, "Observer CSV check disagrees with answer key"
    )
    grouped = {}
    for row in report["issues"]:
        grouped.setdefault(row["cause"], []).append(row["plan_row"])
        if row["disjoint"]:
            grouped.setdefault("disjoint", []).append(row["plan_row"])
    return grouped


def circular_check(request, snapshot):
    """What happens when the original plan is lost and only saved dates survive?"""
    saved, plan = project(snapshot)
    reply = request("preflight", op="render", csv=plan, actor="manager", ko=True)
    rows = rendered(reply, list(saved))
    require(
        "먼저 확인할 상품" not in reply["html"], "Unexpected circular priority list"
    )
    for sku, (first, last) in saved.items():
        require(
            rows[sku] == ("match", ["unpublished"], first * 2, last * 2),
            "Unexpected circular check result",
        )
    return len(rows)


def exercise(request, zone, root, task):
    code = task["batch"]
    private = root / "private" / code
    plan = root / "merchant" / code / "plan.csv"
    drafts = private / "import.csv"
    key = read(private / "key.csv")
    skus = [row["SKU"] for row in key]
    loaded = request("merchant_rehearsal", csv=drafts.read_bytes().decode("ascii"))
    require(loaded == {"imported": 98}, "Incomplete imports")
    before = request("preflight", op="snapshot", skus=skus)
    urgent = inspect_storage(key, before)
    text = plan.read_bytes().decode("ascii")
    joined = csv_control(text, before, key)
    rows = panel(request, text, key, urgent)
    hidden = urgent[0]
    panel(request, text, key, urgent, denied=hidden)
    circular_matches = circular_check(request, before)
    after = request("preflight", op="snapshot", skus=skus)
    require(before == after, "Inspection changed product fields")
    return {
        **task,
        "zone": zone,
        "plan_sha256": digest(plan),
        "drafts_sha256": digest(drafts),
        "controls": controls(key, zone),
        "merchant_join": joined,
        "different": [
            i for i, (state, *_) in enumerate(rows.values(), 1) if state == "different"
        ],
        "unavailable": [
            i
            for i, (state, *_) in enumerate(rows.values(), 1)
            if state == "unavailable"
        ],
        "priority": [
            i
            for i, (_, flags, *_) in enumerate(rows.values(), 1)
            if "disjoint" in flags
        ],
        "restricted_on_recheck": skus.index(hidden) + 1,
        "circular_matches": circular_matches,
        "catalog_unchanged": before == after,
    }


def summary(batches):
    require(
        len(batches) == len({b["batch"] for b in batches}) == 15, "Incomplete batches"
    )
    counts = Counter()
    for item in batches:
        require(item["catalog_unchanged"], "Mutation")
        controls = item["controls"]
        joined = item["merchant_join"]
        moved = [
            i for k in ("shifted", "start_only", "end_only", "both") for i in joined[k]
        ]
        urgent = set(controls["disjoint"])
        flagged = set(item["different"]) | set(item["unavailable"])
        require(
            flagged == set(controls["utc_pair"])
            and len(flagged) == 20
            and flagged <= set(range(1, 101))
            and len(item["different"]) == 18
            and len(item["unavailable"]) == 2
            and sorted(moved) == item["different"]
            and joined["missing"] == item["unavailable"]
            and joined["disjoint"] == item["priority"]
            and item["priority"] == controls["disjoint"]
            and urgent <= set(item["different"])
            and len(urgent) == 2
            and item["circular_matches"] == 98
            and item["restricted_on_recheck"] in urgent,
            "Inconsistent panel",
        )
        counts.update(
            rows=100,
            drafts=98,
            schedule_differences=len(item["different"]),
            unavailable=len(item["unavailable"]),
            plugin_issues=len(flagged),
            merchant_join_issues=len(moved) + len(joined["missing"]),
            merchant_join_disjoint=len(joined["disjoint"]),
            disjoint=len(urgent),
            restricted_rechecks=1,
            circular_matches=item["circular_matches"],
        )
        for name in ("local_dates", "duration", "utc_pair"):
            hits = set(controls[name])
            require(hits <= flagged, "Unexpected control finding")
            counts[name + "_issues"] += len(hits)
            counts[name + "_disjoint_hits"] += len(hits & urgent)
    return dict(counts)


def run():
    from .runtime import store

    batches = []
    with TemporaryDirectory(prefix="ow-rehearsal-") as folder:
        root = Path(folder) / "kit"
        generate(root, SEED)
        tasks = read(root / "private/assignments.csv")
        for team, zone in zip("ABCDE", ZONES, strict=True):
            with store(zone, preflight=True, bytecode=True) as request:
                require(
                    request("preflight", op="activate") == {"activated": True},
                    "Activation failed",
                )
                for task in tasks:
                    if task["team"] == team:
                        batches.append(exercise(request, zone, root, task))
    return {
        "scope": "synthetic_woocommerce_only",
        "merchant_participants": 0,
        "wordpress": "7.2",
        "woocommerce": "11.4.1",
        "plugin_sha256": digest(ZIP),
        "seed": SEED,
        "batches": batches,
        "summary": summary(batches),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--save", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = json.dumps(run(), sort_keys=True, indent=2) + "\n"
    if args.save:
        REPORT.write_text(output, encoding="utf-8")
    elif args.check:
        if REPORT.read_text(encoding="utf-8") != output:
            raise SystemExit("WooCommerce rehearsal differs")
    else:
        print(output, end="")

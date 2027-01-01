"""Check explicit fee scopes, shipping cache hints and blind spots on isolated stores."""

import json
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import catch_renew_rateshift_hooks as prior

THIS = Path(__file__)
PHP = THIS.with_suffix(".php")
ADDON = prior.ROOT / "tools/offerwatch_renew_reprice_events.php"
OUT = prior.ROOT / "results/measured/catch-renew-reprice-events.json"
SHIPPING = ["helperFreeFlush", "helperPaidFlush", "flush"]
FEES = {
    "ext_first": ("A", "04524"),
    "ext_repeat": ("A", "04524"),
    "ext_move": ("C", "63122"),
    "ext_area": ("*", "63122"),
    "ext_product": ("D", "*"),
    "ext_clear": None,
    "ext_hidden": ("D", "04524"),
    "ext_silentClear": None,
    "ext_bad": ("C", "04524"),
    "ext_badClear": None,
    "ext_tooNarrow": ("*", "04524"),
    "ext_restore": None,
}
split = prior.STEPS.index("hide")
STEPS = [*prior.STEPS[:split], *SHIPPING, *prior.STEPS[split:], *FEES]
need = prior.need


def sources():
    return (
        prior.sources()
        | {
            "extensionSource": sha256(
                THIS.read_bytes().split(b"\nPIN =", 1)[0]
            ).hexdigest()
        }
        | {
            str(p.relative_to(prior.ROOT)): sha256(p.read_bytes()).hexdigest()
            for p in (PHP, ADDON, THIS.with_suffix(".sh"), prior.THIS)
        }
    )


def measure():
    anchor = "ow_reply(match ($input['op'])"
    base = prior.PHP.read_text()
    need(base.count(anchor) == base.count("function rs_edit(") == 1)
    ext = (
        PHP.read_text()
        .removeprefix("<?php")
        .replace(
            "require __DIR__.'/addon.php';", ADDON.read_text().removeprefix("<?php")
        )
    )
    origin = sources()
    with TemporaryDirectory() as tmp:
        combined = Path(tmp) / "extended.php"
        combined.write_text(
            base.replace("function rs_edit(", "function rs_original_edit(").replace(
                anchor, ext + anchor
            )
        )
        with (
            patch.object(prior, "STEPS", STEPS),
            patch.object(prior, "PHP", combined),
            patch.object(prior, "sources", lambda: origin),
        ):
            return prior.measure()


PIN = "2dc014ef097a0c32ff54cf2e00597c125bae360df4ee49d4668701701c9efd29"

ALL = set(range(len(prior.CASES)))
STAR = [["*", "*"]]
MODES = (
    "old",
    "cache",
    "broad",
    "scoped",
    "area",
    "rules",
    "rulesArea",
    "changedAreas",
    "always",
)


def read():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def matches(scope):
    sku, area = scope
    return {
        i
        for i, (code, k) in enumerate(prior.CASES)
        if sku in ("*", "RS-" + k) and area in ("*", code)
    }


def policy(rules, code):
    """Exact postcode or national default, flat and minimum-only free methods."""
    for area, methods in rules["zones"]:
        if area in (code, "KR"):
            return (
                methods,
                rules["hide"] if any(k == "free" for k, _ in methods) else None,
            )
    return None


def affected(before, after):
    # A product write can change the unit price without any shipping-policy change.
    if {"product", "variation"}.intersection(after["events"]):
        return ALL
    if "fee" in after["reasons"] and "shippingVersion" in after["reasons"]:
        return ALL
    by_area = set()
    if "fee" in after["reasons"]:
        for _, area in after["scopes"]:
            by_area.update(matches(("*", area)))
    for i, (code, _) in enumerate(prior.CASES):
        if policy(before["rules"], code) != policy(after["rules"], code):
            by_area.add(i)
    return by_area


def selects(before, after, method):
    """Choose synthetic cart requests using only the published hints and optional rules."""
    if method not in MODES:
        raise ValueError("Unsupported wake policy")
    if method == "changedAreas":
        return affected(before, after)
    if method == "always" or after["events"]:
        return ALL
    if method == "old":
        return set()
    if "shippingVersion" in after["reasons"]:
        return ALL
    if method == "cache":
        return set()
    if method in ("rules", "rulesArea") and before["rules"] != after["rules"]:
        return ALL
    if method == "broad" and after["scopes"]:
        return ALL
    if method in ("area", "rulesArea"):
        return set().union(*(matches(("*", area)) for _, area in after["scopes"]))
    return set().union(*(matches(s) for s in after["scopes"]))


def changes(before, after):
    return {k for k in ALL if before["carts"][k][-1] != after["carts"][k][-1]}


def score(rows, method, subset=None):
    selected = changed = hits = wakes = noops = complete = total = 0
    missed = {}
    for left, right in prior.pairwise(rows):
        step = right["step"]
        if subset is not None and step not in subset:
            continue
        delta = changes(left, right)
        choice = selects(left, right, method)
        total += bool(delta)
        wakes += bool(choice)
        noops += bool(choice and not delta)
        changed += len(delta)
        hits += len(delta & choice)
        selected += len(choice)
        complete += bool(delta and delta <= choice)
        if not delta <= choice:
            missed[step] = sorted(delta - choice)
    return {
        "changes": total,
        "complete": complete,
        "wakes": wakes,
        "noop": noops,
        "pairs": changed,
        "covered": hits,
        "checks": selected,
        "missed": missed,
    }


def replay(rows, method, zone="04524", sku="C", cap=95000):
    """Use only checked totals to update this repeat subscriber's memory."""
    i = prior.CASES.index((zone, sku))
    previous = known = rows[0]["carts"][i][-1]
    hits, missed, late = [], [], []
    for left, right in prior.pairwise(rows):
        step = right["step"]
        total = right["carts"][i][-1]
        requested = i in selects(left, right, method)
        candidate = requested and total <= cap < known
        if total <= cap < previous:
            (hits if candidate else missed).append(step)
        elif candidate:
            late.append(step)
        if requested:
            known = total
        previous = total
    return {"hits": hits, "misses": missed, "late": late}


def expected_fee(step):
    if step in ("extra", "removeExtra"):
        return STAR
    if step in ("localized", "removeLocal"):
        return [["RS-B", "63122"]]
    if step not in FEES or step in ("ext_hidden", "ext_silentClear"):
        return []
    if step in ("ext_bad", "ext_badClear"):
        return STAR
    if step == "ext_tooNarrow":
        return [["RS-A", "04524"]]
    scope = FEES[step]
    old = FEES.get(STEPS[STEPS.index(step) - 1])
    return [
        list(s)
        for s in sorted(
            {
                (a if a == "*" else "RS-" + a, b)
                for a, b in [s for s in [old, scope] if s]
            },
            key=lambda s: ":".join(s),
        )
    ]


def reference(step):
    if step in SHIPPING:
        return "ajaxFree" if step == "helperFreeFlush" else "helperPaid"
    return "removeLocal" if step in FEES else step


def validate(data):
    need(data["sources"] == sources() and len(data["runs"]) == 2)
    need(data["probes"] == [list(c) for c in prior.CASES])
    legacy = prior.read()
    prior.validate(legacy)
    originals = {row["step"]: row for row in legacy["runs"][0]["rows"]}
    for reverse, run in zip((False, True), data["runs"], strict=True):
        need(run["versions"] == prior.VERSIONS and run["reverseProbes"] is reverse)
        need(run["rows"] == data["runs"][0]["rows"])
        for step, row in zip(["base", *STEPS], run["rows"], strict=True):
            need(row["step"] == step)
            target = originals[reference(step)]
            need(row["rules"] == target["rules"])
            bills = [c.copy() for c in target["carts"]]
            if FEES.get(step):
                sku, area = FEES[step]
                for k in matches([sku if sku == "*" else "RS-" + sku, area]):
                    bills[k][2] = 2
                    bills[k][3] += 2
            need(bills == row["carts"])
            if step in SHIPPING or step in FEES:
                need(row["status"] is None and row["events"] == [])
            else:
                need(
                    row["status"] == target["status"]
                    and row["events"] == target["events"]
                )
            if step == "base":
                continue
            need(row["read"] == row["setup"] == 0)
            need(row["prior"] == ([] if step in SHIPPING else None))
            scopes = expected_fee(step)
            reasons = ["fee"] if scopes else []
            if step in ("ext_bad", "ext_badClear"):
                reasons.append("unknownScope")
            if step in CACHE_STEPS:
                reasons.append("shippingVersion")
                scopes = STAR
            need(row["reasons"] == sorted(reasons) and row["scopes"] == scopes)
    return data["runs"][0]["rows"]


CACHE_STEPS = set(SHIPPING) | {
    "ajaxPaid",
    "ajaxFree",
    "countryFirst",
    "postcodeFirst",
    "zoneRename",
    "deleteFree",
    "restoreFree",
    "deleteZone",
}


def main():
    if sys.argv[1:] == ["--inside"]:
        print(json.dumps(measure(), indent=2))
        return
    if sys.argv[1:]:
        raise SystemExit("No arguments for offline verification")
    rows = validate(read())
    earlier = [r for r in rows if r["step"] not in SHIPPING and r["step"] not in FEES]
    for group, steps in [("previous", prior.STEPS), ("extension", FEES), ("all", None)]:
        for m in MODES:
            value = score(rows, m, steps)
            print(
                group,
                m,
                value["complete"],
                "/",
                value["changes"],
                "moves,",
                value["covered"],
                "/",
                value["pairs"],
                "changed carts,",
                value["checks"],
                "requested",
            )
    for m in ("old", "scoped", "rules", "changedAreas"):
        print("repeat", m, replay(earlier, m))


if __name__ == "__main__":
    main()

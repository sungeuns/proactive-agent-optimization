"""Paired-path calibration and blind spots using checked guest-cart histories."""

import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import product

from tools.sale_times import require, unique

from . import sieve

PLAN = sieve.PLAN.with_name("booth-audit-plan.ko.md")
PIN = "90cff993fa84973bee8d916076ff3e8d0fb39a1f0fe9c87787fe7dcca014ec09"
OUT = sieve.OUT.parent.parent / "booth-audit.json"
GROUPS = (
    "site",
    "shipping",
    "route",
    "sku",
    "scene",
    "scene_route",
    "sku_scene",
    "row",
)
SELLERS = ("full", "none", "sku", "shared")
DELTAS = {"same": (0, 0), "address": (-1, 0), "get": (0, 60), "both": (-1, 60)}
LANES = ("first", "second")


@dataclass(frozen=True)
class Row:
    shop: int
    tick: int
    sku: int
    scene: str
    value: int
    paid: tuple

    @property
    def route(self):
        return self.sku % 4 == 3

    def group(self, kind):
        return self.shop, {
            "site": (),
            "shipping": self.sku % 2 == self.shop,
            "route": self.route,
            "sku": self.sku,
            "scene": self.scene,
            "scene_route": (self.scene, self.route),
            "sku_scene": (self.sku, self.scene),
            "row": (self.tick, self.sku),
        }[kind]


def observations(data):
    rows = []
    for shop in data["shops"]:
        for t, c in enumerate(shop["cases"]):
            for i, k in enumerate(sieve.KEYS):
                paid = tuple(m for m, v in c["seller"].items() if k in v[2])
                rows.append(
                    Row(
                        int(shop["swap"]),
                        t,
                        i,
                        c["scene"],
                        c["seller"]["full"][2][k][2],
                        paid,
                    )
                )
    return rows


def estimated(row, condition):
    all_rows, target = DELTAS[condition]
    return row.value + all_rows + target * row.route


def paired(rows, fast, kind):
    """Only safe with a separately guaranteed, stable additive path difference."""
    require(len(rows) == len(fast))
    offsets = {}
    corrected = []
    for row, estimate in zip(rows, fast, strict=True):
        key = row.group(kind)
        if key not in offsets:
            offsets[key] = estimate - row.value
        corrected.append(estimate - offsets[key])
    return corrected


def posts(values, cap):
    # Each key is one tick. Keep ties, measuring two distinct prior events.
    return {
        t: x
        for t, x in enumerate(values)
        if x <= cap and sum(y <= x for y in values[:t]) < 2
    }


def compare(truth, fast, cap):
    require(len(truth) == len(fast))
    actual = posts(truth, cap)
    proposed = posts(fast, cap)
    out = Counter(
        wrong_estimates=sum(x != y for x, y in zip(truth, fast, strict=True)),
        missing=len(actual.keys() - proposed.keys()),
        extra=len(proposed.keys() - actual.keys()),
        price=sum(actual[t] != proposed[t] for t in actual.keys() & proposed.keys()),
    )
    out["changed"] = out["missing"] + out["extra"] + out["price"]
    eligible = [t for t, x in enumerate(truth) if x <= 10000]
    guesses = [t for t, x in proposed.items() if x <= 10000]
    for i, lane in enumerate(LANES):
        target = eligible[i] if i < len(eligible) else None
        sent = guesses[i] if i < len(guesses) else None
        confirmed = sent is not None and truth[sent] == proposed[sent]
        # One fresh full control exactly at the selected candidate. A mismatched
        # price is never accepted, including a still-affordable lower price.
        for key, flag in {
            "target": target is not None,
            "checks": sent is not None,
            "rejected": sent is not None and not confirmed,
            "rejected_target": sent is not None and sent == target and not confirmed,
            "over": sent is not None and truth[sent] > 10000,
            "exact": confirmed and sent == target,
            "off_time": confirmed and sent != target,
            "quiet": target is not None and sent != target,
            "no_offer": target is not None and target not in guesses,
        }.items():
            out[lane + "_" + key] = int(flag)
    return out


def replay(rows, fast):
    by_item = defaultdict(list)
    for r, x in zip(rows, fast, strict=True):
        by_item[r.shop, r.sku].append((r.value, x))
    result = Counter()
    for (_, sku), events in by_item.items():
        result.update(
            compare([e[0] for e in events], [e[1] for e in events], 10000 + sku)
        )
    return dict(result)


def hidden(rows, delta, per_scene):
    paths = defaultdict(list)
    for row in rows:
        paths[row.shop, row.sku].append(row)
    counts = Counter()
    for (_, sku), path in paths.items():
        truth = [r.value for r in path]
        for scene in dict.fromkeys(r.scene if per_scene else None for r in path):
            estimates = [
                r.value + delta * (scene is None or r.scene == scene) for r in path
            ]
            diff = compare(truth, estimates, 10000 + sku)
            affected = diff["changed"] > 0
            counts["worlds"] += 1
            counts["public"] += affected
            counts["max_changed"] = max(counts["max_changed"], diff["changed"])
            for lane in LANES:
                counts[lane + "_lost"] += diff[lane + "_exact"] < diff[lane + "_target"]
                counts[lane + "_quiet"] += diff[lane + "_quiet"]
            for label, hit in {
                "initial": sku == 0 and (scene is None or scene == path[0].scene),
                "each_version": sku == 0,
            }.items():
                counts[label + "_detected"] += hit
                counts[label + "_miss_public"] += not hit and affected
                counts[label + "_miss_first"] += (
                    not hit and diff["first_exact"] < diff["first_target"]
                )
    return dict(counts)


def triage(rows, fast, probes):
    """First-tick alarm. On discrepancy use full results for that entire shop."""
    controls = {
        (r.shop, r.sku): estimate == r.value
        for r, estimate in zip(rows, fast, strict=True)
        if r.tick == 0 and r.sku in probes
    }
    blocked = {shop for (shop, _), match in controls.items() if not match}
    selected = [
        r.value if r.shop in blocked else estimate
        for r, estimate in zip(rows, fast, strict=True)
    ]
    # Reuse the paired controls as that tick's full quotes, with one fast
    # request at each sentinel even in quarantined shops.
    operations = sum(
        4 if r.tick == 0 and r.sku in probes else 3 if r.shop in blocked else 1
        for r in rows
    )
    return [len(blocked), operations, replay(rows, selected)["changed"]]


def costs(rows, buyer):
    result = {}
    for mode in SELLERS:
        used = [row for row in rows if mode in row.paid]
        n = len(used)
        arms = {}
        for kind in GROUPS:
            counts = Counter(row.group(kind) for row in used)
            pairs = len(counts)
            # A singleton costs 3 for the reference alone instead of 1+3.
            solitary = sum(v == 1 for v in counts.values())
            paired_cost = n + 3 * pairs
            arms[kind] = [pairs, paired_cost, paired_cost - solitary]
        result[mode] = {
            "sellers": n,
            "full_with_first": 3 * (n + buyer),
            "groups": arms,
        }
    return result


def report():
    require(sieve.digest(PLAN) == PIN)
    data = sieve.load()
    rows = observations(data)
    measured = sieve.summary(data)
    blind = {}
    calibration = {}
    alarms = {}
    for condition in DELTAS:
        fast = [estimated(r, condition) for r in rows]
        blind[condition] = replay(rows, fast)
        alarms[condition] = {
            "X00": triage(rows, fast, [0]),
            "X00_X03": triage(rows, fast, [0, 3]),
        }
        calibration[condition] = {}
        for kind in GROUPS:
            corrected = paired(rows, fast, kind)
            diff = replay(rows, corrected)
            calibration[condition][kind] = [diff["wrong_estimates"], diff["changed"]]
            if kind in ("sku", "route", "scene_route", "sku_scene", "row"):
                require(not diff["wrong_estimates"])
    for lane, label in zip(LANES, ("json", "retry"), strict=True):
        require(blind["same"][lane + "_exact"] == measured[label])
    require(not blind["same"]["changed"])
    # An observed discrepancy can be local. Applying it to unrelated rows is
    # a separate failure from overlooking a discrepancy at an unsampled SKU.
    witness = [r.value - int(r.shop == 0 and r.sku == 0) for r in rows]
    alarms["X00_only_A"] = {
        "before": replay(rows, witness)["changed"],
        "naive_site": replay(rows, paired(rows, witness, "site"))["changed"],
        "X00": triage(rows, witness, [0]),
    }
    return {
        "plan": PIN,
        "source": sieve.PIN,
        "poll": 3 * len(rows),
        "limit": 3 * len(rows) // 10,
        "buyer_ops": {"first": 3 * measured["json"], "second": 3 * measured["retry"]},
        "blind": blind,
        "calibration": calibration,
        "alarms": alarms,
        "hidden": {
            key + str(delta): hidden(rows, delta, key == "sku_scene")
            for key, delta in product(("sku", "sku_scene"), (-1, 60))
        },
        "costs": costs(rows, measured["json"]),
    }


def load():
    saved = json.loads(OUT.read_text(), object_pairs_hook=unique)
    require(saved == report())
    return saved


if __name__ == "__main__":
    data = load()
    print(
        "Verified",
        data["poll"] // 3,
        "cart histories and",
        sum(s["worlds"] for s in data["hidden"].values()),
        "hidden-offset scenarios.",
    )

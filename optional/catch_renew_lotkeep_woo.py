"""LotKeep, real disposable WooCommerce carts and synthetic shop-side rule changes."""

import json
import sys
import tempfile
from collections import Counter
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from optional import catch_renew_lotsync_hook as prior
from tools import offerwatch_renew_lotbell as lot
from tools import offerwatch_renew_lotkeep as keep
from tools.offerwatch_renew_lotsync_group import Group

ROOT = Path(__file__).resolve().parents[1]
PHP = Path(__file__).with_suffix(".php").resolve()
RESULT = ROOT / "results/measured/catch-renew-lotkeep-woo.json"
POOLS = ("separate", "shared")
HOLDS = {
    "holdQ": (3, 0),
    "holdS": (0, 3),
    "holdBoth": (1, 1),
    "holdOne": (0, 1),
    "holdAll": (4, 0),
}
SCENES = (*HOLDS, *prior.RULES, "other", "masked")


def run(reverse):
    if type(reverse) is not bool:
        raise ValueError("direction must be boolean")
    from optional import catch_renew_clerk_live as lab
    from tests.test_catch_renew_rulebell_woo import SEED

    with tempfile.TemporaryDirectory(dir=ROOT / "artifacts", prefix="k") as root:
        folder = Path(root) / "tmp"
        folder.mkdir()
        tmp = SimpleNamespace(
            TemporaryDirectory=lambda **kw: tempfile.TemporaryDirectory(
                dir=folder, prefix=kw["prefix"]
            )
        )
        with (
            patch.object(lab.runtime, "tempfile", tmp),
            lab.store(Path(root)) as (_, call),
        ):

            def invoke(script):
                p = call("eval", script)
                if p.returncode or p.stderr:
                    raise RuntimeError("isolated WooCommerce probe failed")
                return p.stdout.strip()

            if invoke(SEED) != b"ready":
                raise RuntimeError("seed failed")

            def sample(op, pool="", scene=""):
                raw = invoke(
                    f'$op="{op}";$pool="{pool}";$scene="{scene}";'
                    f"$reverse={json.dumps(reverse)};require {json.dumps(str(PHP))};"
                )
                return json.loads(raw) if op != "close" else raw

            versions = sample("setup")
            rows = []
            for pool, scene in order(reverse):
                first, middle = sample("start", pool, scene)
                stored, last = sample("restart", pool, scene)
                rows.append(
                    {
                        "pool": pool,
                        "scene": scene,
                        "frames": [first, middle, last],
                        "stored": stored,
                    }
                )
            if sample("close") != b"closed":
                raise RuntimeError("cleanup failed")
            return {"versions": versions, "reverse": reverse, "rows": rows}


def order(reverse):
    plan = [(pool, name) for name in SCENES for pool in POOLS]
    return plan[::-1] if reverse else plan


PIN = "60d0b9eb3183c04bddc40f4e7c9e9fc62241b2776b6e427b40f3d08f5cffe396"
ALL = list(lot.PAIRS)
WATCHES = [
    {
        "id": pair,
        "repeat": True,
        "a": int(pair[0]),
        "b": int(pair[1]),
        "fee": 4000,
        "cap": sum(map(int, pair)) * 96000 + 4000,
    }
    for pair in ALL
]
SHOP = "OW"
CONFIG = {"shop": SHOP, "skus": prior.SKUS, "watches": WATCHES}


def need(value):
    if not value:
        raise ValueError("invalid disposable WooCommerce trace")


def check_frame(sample, pool, case, middle):
    need(set(sample) == {"fields", "menu", "held", "stock", "display", "last", "carts"})
    rule = case if middle and case in prior.MENUS else "open"
    fields = prior.RULES.get(rule)
    if middle and case == "masked":
        fields = None
    need(fields == sample["fields"])
    held = HOLDS.get(case, (0, 0)) if middle else (0, 0)
    if pool == "shared":
        held = (sum(held),) * 2
    need(list(held) == sample["held"])
    items = [
        {"sku": sku, "unit": 96000, "left": 4 - n}
        for sku, n in zip(prior.SKUS, held, strict=True)
    ]
    need(sample["stock"] == {"relation": pool, "items": items})
    for public_item, item in zip(sample["display"], items, strict=True):
        # The all-held case returned the on-hand limit in these installations.
        need(
            public_item
            == {"html": [96000, 4, True], "api": ["96000", item["left"] or 4, True]}
        )
    need(
        len(sample["last"]) == 4
        and all(type(n) is int and n in (0, 2) for n in sample["last"])
    )
    public = lot.publish(prior.local(sample), prior.SKUS)
    need(public["allowed"] == sample["menu"])
    available = []
    for pair, cart in zip(ALL, sample["carts"], strict=True):
        amount, errors = cart
        if amount is None:
            if case in HOLDS:
                need(errors == ["woocommerce_rest_product_partially_out_of_stock"])
            else:
                need(
                    errors
                    == ["lotbell_foreign" if rule == "other" else "lotbell_quantity"]
                )
        else:
            need(
                errors == []
                and type(amount) is int
                and amount == sum(map(int, pair)) * 96000
            )
            available.append(pair)
    if fields is not None:
        need(available == sample["menu"])
    else:
        need(available == (["11", "12"] if rule == "other" else ALL))
    return available


def series(row):
    """Compare the PHP checkpoints to the Python publisher and an intermittent reader."""
    scope = keep.identity(SHOP, prior.SKUS, "lotkeep")
    seller = keep.create(scope)
    reader = keep.create(scope, CONFIG)
    packets = []
    for index, sample in enumerate(row["frames"], 1):
        packet = keep.publish(seller, {"observed": index, "local": prior.local(sample)})
        need(packet["lastShort"] == sample["last"])
        need(packet["current"]["menu"]["allowed"] == sample["menu"])
        packets.append(packet)
    first, middle, final = packets
    need(first["current"]["menu"] == final["current"]["menu"])
    need(first["current"]["menu"]["allowed"] == ALL)
    need(first["lastShort"] == [0] * 4)
    need(row["stored"] == middle["lastShort"] == final["lastShort"])

    # The reader observes only the endpoints. No extra cart fields go into the packets.
    def accept(at, packet):
        return keep.accept(reader, {"now": at, "packet": packet, "cancel": []})

    need(not accept(1, first)["changed"])
    restored = accept(3, final)
    need(restored["result"] == "current")
    need(not accept(4, final)["changed"])
    need(accept(5, first)["result"] == "older")
    for name, entry in restored["inbox"].items():
        need(entry["total"] == sum(map(int, name)) * 96000 + 4000)
    need(sorted(restored["inbox"]) == sorted(restored["changed"]))
    # Check both the full stream and a reader with no history marks.
    full = keep.create(scope, CONFIG)
    continuous = Group(CONFIG)
    cleared = keep.create(scope, CONFIG)
    for index, packet in enumerate(packets, 1):
        complete = keep.accept(full, {"now": index, "packet": packet, "cancel": []})
        raw = continuous.apply(index, packet["current"])
        if index != 2:
            lost = keep.accept(
                cleared,
                {"now": index, "packet": packet | {"lastShort": [0] * 4}, "cancel": []},
            )
            need(not lost["changed"])
    need(
        complete["changed"] == restored["changed"]
        and complete["inbox"] == restored["inbox"]
    )
    # The LotSync group sees the menu at every tick, never the four marks.
    need(
        raw["actions"]
        == {
            name: ["display", entry["total"]]
            for name, entry in restored["inbox"].items()
        }
    )
    return set(restored["changed"]), final["current"]["seq"]


def scene(row):
    need(set(row) == {"pool", "scene", "frames", "stored"})
    pool, case = row["pool"], row["scene"]
    need(pool in POOLS and case in SCENES)
    first, mid, final = row["frames"]
    need(first == final | {"last": [0, 0, 0, 0]})
    available = [
        check_frame(sample, pool, case, i == 2)
        for i, sample in enumerate(row["frames"], 1)
    ]
    need(available[0] == available[2] == ALL)
    changed, seq = series(row)
    need(seq == (1 if first["menu"] == mid["menu"] else 3))
    known = mid["menu"] is not None
    truth = set(ALL) - set(available[1])
    need(changed == (truth if known else set()))
    global_short = any(row["stored"])
    stock_short = {
        pair
        for pair in ALL
        if not lot.base.evaluate(
            mid["stock"], int(pair[0]), int(pair[1]), 0, 4 * 96000
        )["enough"]
    }
    result = {
        "observed": Counter(
            scenes=1,
            carts=12,
            unknown=int(not known),
            seq_gap=int(seq == 3),
            changed_display=int(mid["display"] != first["display"]),
            held=int(case in HOLDS),
            same_last=int(first["last"] == final["last"]),
        )
    }
    for pair in ALL:
        yes = pair in truth
        a, b = map(int, pair)
        left, right = (item["api"][1] for item in mid["display"])
        exceeds = a > left or b > right
        stats = Counter(
            cases=1,
            blocked=int(yes),
            known_blocked=int(yes and known),
            unknown_blocked=int(yes and not known),
            unknown_allowed=int(not yes and not known),
            continued=int(not yes),
            held_blocked=int(yes and case in HOLDS),
            rule_blocked=int(yes and known and case not in HOLDS),
        )
        for label, decision in (
            ("endpoints", False),
            ("gap", seq > 2),
            ("any_denial", global_short),
            ("api", exceeds),
            ("api_pool", a + b > left if pool == "shared" else exceeds),
            ("stock", pair in stock_short),
            ("all_menus", known and pair not in mid["menu"]),
            ("pair", pair in changed),
        ):
            stats[label + "_hit"] += decision and yes
            stats[label + "_false"] += decision and not yes
            stats[label + "_miss"] += not decision and yes
        result[pair] = stats
    return result


def analyze(trials):
    result = {key: Counter() for key in ("observed", "all", *ALL)}
    buckets = {k: {} for k in ("ends", "jump", "any", "tuple")}
    reference = {}
    for reverse, trial in zip([False, True], trials, strict=True):
        need(set(trial) == {"versions", "reverse", "rows"})
        need(trial["versions"][:2] == ["7.2", "11.4.1"] and trial["reverse"] is reverse)
        for key, row in zip(order(reverse), trial["rows"], strict=True):
            need(key == (row["pool"], row["scene"]))
            item = scene(row)
            for name, part in item.items():
                result[name].update(part)
                if name in ALL:
                    result["all"].update(part)
            if not reverse:
                reference[key] = row
            else:
                need(reference[key] == row)
            # Least possible errors for a deterministic 2+1 decision within
            # each set of indistinguishable observations, even using the labels.
            first, mid, _ = row["frames"]
            ends = (row["pool"], json.dumps(first["display"], sort_keys=True))
            jump = ends + (mid["menu"] != first["menu"],)
            any_denial = jump + (any(row["stored"]),)
            detailed = jump + (tuple(row["stored"]),)
            for kind, group in [
                ("ends", ends),
                ("jump", jump),
                ("any", any_denial),
                ("tuple", detailed),
            ]:
                buckets[kind].setdefault(group, [0, 0])[item["21"]["blocked"]] += 1
    result["oracle_21_min_errors"] = {
        name: sum(min(cell) for cell in partition.values())
        for name, partition in buckets.items()
    }
    return result


def frozen():
    raw = RESULT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--live"]):
        sys.exit("usage: python3 -B -S -m optional.catch_renew_lotkeep_woo [--live]")
    rows = [run(reverse) for reverse in (False, True)] if sys.argv[1:] else frozen()
    print(json.dumps(analyze(rows), sort_keys=True, indent=2))

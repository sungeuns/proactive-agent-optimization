"""Local PromoFull replay. Anonymous, disjoint cohorts, no live carts or device sends."""

import hashlib
import itertools
import json
import sys
from collections import Counter, defaultdict
from datetime import date

from . import catch_clock_retail as clock
from . import lantern_terms_panel as terms

ROOT = clock.ROOT
FILE = ROOT / "results/measured/catch-seen-history.json"
PLAN = ROOT / "research/catch-seen-history-plan.ko.md"
PLAN_ID = "798b545bfe655a7243356e23afb23b3ef0b5094e90f6d9f16b0f247570534308"
CLOCK_ID = "07580dceb48c6237ece794f01b303a546cd21cd3046e8acc13aa32d8225a3edd"
PIN = "9f1216e03da33061fc944851fd2ba655c921f2ccd628cc78f9dea184d2aaab04"
CREDIT = {
    "source": "OpenIsraeliSupermarkets and erlichsefi, PromoFull",
    "links": [
        "https://github.com/OpenIsraeliSupermarkets/daily-publish-supermarket-data",
        "https://www.kaggle.com/datasets/erlichsefi/israeli-supermarkets-2024",
    ],
    "license": "https://creativecommons.org/licenses/by-nc-sa/3.0/igo/",
    "changes": "Ranked anonymous cohorts and date offsets for hypothetical device history. Non-commercial research only.",
}


def need(test):
    if not test:
        raise ValueError("Inconsistent offer memory study")


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def sources():
    need(
        clock.digest(PLAN) == PLAN_ID
        and clock.digest(clock.OUT) == CLOCK_ID
        and clock.digest(terms.OUT) == terms.PIN
    )
    manifest = json.loads(clock.OUT.read_bytes())
    result = {}
    for label, section, name, base, seller in (
        ("good_nov", "repeat", "good_new", "clock-sample", "goodpharm"),
        ("good_dec", "base", "goodpharm", "folio-history", "goodpharm"),
        ("bareket", "base", "bareket", "shift-history", "bareket"),
        ("netiv", "repeat", "netivhased", "clock-sample", "netivhased"),
    ):
        records = manifest[section]["series"][name]["0"]["days"]
        by_day = {stamp: (base, v, sha, size) for v, stamp, sha, size in records}
        if label == "good_nov":
            for r in json.loads(terms.OUT.read_bytes())["source"]["good_new"]["files"]:
                by_day[r["day"]] = (
                    "terms-panel",
                    r["version"],
                    r["sha256"],
                    r["bytes"],
                )
        result[label] = [
            (
                ROOT / "artifacts" / folder / f"{seller}-{version}.csv",
                {"day": stamp, "sha256": sha, "bytes": size},
            )
            for stamp, (folder, version, sha, size) in sorted(by_day.items())
        ]
    need(sum(map(len, result.values())) == 59)
    return result


def normalize(series):
    # The rank preserves only the within-cohort order and equality of amounts.
    amounts = sorted({row[0] for page in series for row in page if len(row) == 3})
    rank = {price: i for i, price in enumerate(amounts)}
    codes, sequence = {}, []
    for page in series:
        out = []
        for state in page:
            out.append(
                state[0]
                if len(state) == 1
                else codes.setdefault((rank[state[0]], *state[1:]), len(codes))
            )
        sequence.append(out)
    return [list(map(list, codes)), sequence]


def interests(entries):
    branches = defaultdict(list)
    for key in entries:
        branches[key[:2]].append(key)
    groups = []
    for keys in branches.values():
        keys.sort(key=lambda k: hashlib.sha256(encode(("cohort-1", *k))).digest())
        groups.extend(keys[i : i + 20] for i in (0, 20) if i < len(keys))
    return groups


def extract_block(label, files):
    base = date.fromisoformat(files[0][1]["day"])
    groups, paths = [], []
    audit = Counter()
    for i, (path, meta) in enumerate(files):
        need(path.stat().st_size == meta["bytes"])
        stores, products = clock.snapshot(path, meta)
        day = meta["day"]
        eligible = {}
        multiple = set()
        for key, records in products.items():
            items = [r for r in records if day < r[3]]
            if len(items) > 1:
                multiple.add(key)
            elif items:
                eligible[key] = items[0]
        audit.update(unique=len(eligible), ambiguous=len(multiple))
        if not i:
            groups = interests(eligible)
            paths = [[] for _ in groups]
            audit.update(
                enrolled=len(eligible), branches=len({k[:2] for k in eligible})
            )
        for keys, pages in zip(groups, paths, strict=True):
            page = []
            for key in keys:
                if key in eligible:
                    price, _, start, end = eligible[key]
                    page.append(
                        (
                            price,
                            (date.fromisoformat(start) - base).days,
                            (date.fromisoformat(end) - base).days,
                        )
                    )
                elif key in multiple:
                    page.append((-3,))
                elif key[:2] not in stores:
                    page.append((-1,))
                else:
                    page.append((-2,))
            pages.append(page)
    print("Replayed", label, file=sys.stderr, flush=True)
    return {"audit": dict(audit), "groups": sorted(normalize(p) for p in paths)}


def extract():
    return {
        "license": CREDIT,
        "inputs": [CLOCK_ID, terms.PIN, PLAN_ID],
        "blocks": {k: extract_block(k, v) for k, v in sources().items()},
    }


METHODS = (
    "price",
    "expiry",
    "rotate",
    "previous",
    "prior_attempt",
    "attempts",
    "last",
    "last_batch",
    "last_item",
    "seen",
    "seen_rotate",
    "seen_item",
    "seen_price",
    "skip",
)
FIELDS = (
    "lists",
    "reads",
    "potential",
    "new_conditions",
    "new_starts",
    "price_keys",
    "item_keys",
    "checks",
    "failed",
    "repeat_checks",
    "repeat_success",
    "retry",
    "unique",
    "first",
    "changed",
    "starts",
    "prices",
    "items",
    "missed",
    "later",
    "peak_keys",
)
PHASES = tuple(range(5))
FAILURE = [
    [hashlib.sha256(encode(["display", t, i])).digest()[0] % 5 for i in range(20)]
    for t in range(25)
]


def ready(group, subset="all"):
    codes, sequence = group
    need(subset in ("all", "after", "lower"))
    pages = []
    base = [codes[k][0] for k in sequence[0]]
    for page in sequence:
        active = []
        for i, idx in enumerate(page):
            if idx < 0:
                continue
            cost, start, end = codes[idx]
            if (
                cost > base[i]
                or (subset == "after" and start <= 0)
                or (subset == "lower" and cost >= base[i])
            ):
                continue
            active.append((i, cost, start, end))
        pages.append(tuple(sorted(active, key=lambda row: (row[3], row[1], row[0]))))
    return pages


def priority(method, page, cap, state, size):
    # All policy branches receive the same current page. Historical state only
    # changes ranking. The evaluator's sets are never used in this function.
    if method == "price":
        return sorted(page, key=lambda row: (row[1], row[3], row[0]))[:cap]
    if method == "expiry":
        return page[:cap]
    if method in ("rotate", "seen_rotate"):
        return sorted(
            page,
            key=lambda r: (
                method == "seen_rotate" and r in state["seen"],
                (r[0] - state["cursor"]) % size,
            ),
        )[:cap]
    if method == "skip":
        return [r for r in page if r not in state["seen"]][:cap]
    if method == "last_item":
        return sorted(page, key=lambda row: state["last_item"].get(row[0]) == row)[:cap]
    if method == "seen_item":
        return sorted(page, key=lambda row: row[0] in state["seen_item"])[:cap]
    if method == "seen_price":
        return sorted(page, key=lambda row: row[:2] in state["seen_price"])[:cap]
    return sorted(page, key=state[method].__contains__)[:cap]


def empty():
    return {
        "previous": set(),
        "prior_attempt": set(),
        "attempts": set(),
        "last": set(),
        "last_batch": set(),
        "last_item": {},
        "seen": set(),
        "seen_price": set(),
        "seen_item": set(),
        "cursor": 0,
    }


def advance(state, method, page, chosen, success, size):
    # Clear all unrelated state at each simulated restart.
    if method == "previous":
        state["previous"] = set(page)
    elif method == "prior_attempt":
        state["prior_attempt"] = set(chosen)
    elif method == "attempts":
        state["attempts"].update(chosen)
    elif method == "last" and success:
        state["last"] = {success[-1]}
    elif method == "last_batch":
        state["last_batch"] = set(success)
    elif method == "last_item":
        state["last_item"].update((r[0], r) for r in success)
    elif method == "seen_price":
        state["seen_price"].update(r[:2] for r in success)
    elif method == "seen_item":
        state["seen_item"].update(r[0] for r in success)
    elif method in ("seen", "seen_rotate", "skip"):
        state["seen"].update(success)
    if chosen and method in ("rotate", "seen_rotate"):
        state["cursor"] = (chosen[-1][0] + 1) % size


def successful(t, row, phase):
    return phase is None or FAILURE[t][row[0]] != phase


def evaluate(pages, size, method, cap=3, phase=None):
    need(
        method in METHODS and phase in (None, *PHASES) and type(cap) is int and cap > 0
    )
    state = empty()
    opportunities = set()
    checked = set()
    shown = set()
    initial = set(pages[0])
    calls = failed = again = duplicate = retry = first = peak = 0
    for t, page in enumerate(pages):
        selected = priority(method, page, cap, state, size)
        success = []
        for row in selected:
            calls += 1
            again += row in shown
            retry += row in checked and row not in shown
            checked.add(row)
            if not successful(t, row, phase):
                failed += 1
                continue
            first += row not in opportunities
            duplicate += row in shown
            shown.add(row)
            success.append(row)
        advance(state, method, page, selected, success, size)
        opportunities.update(page)
        if method not in ("price", "expiry", "rotate"):
            key = "seen" if method in ("seen_rotate", "skip") else method
            peak = max(peak, len(state[key]))
    return {
        "lists": 1,
        "reads": len(pages),
        "potential": len(opportunities),
        "new_conditions": len(opportunities - initial),
        "new_starts": sum(row[2] > 0 for row in opportunities),
        "price_keys": len({r[:2] for r in opportunities}),
        "item_keys": len({r[0] for r in opportunities}),
        "checks": calls,
        "failed": failed,
        "repeat_checks": again,
        "repeat_success": duplicate,
        "retry": retry,
        "unique": len(shown),
        "first": first,
        "changed": len(shown - initial),
        "starts": sum(r[2] > 0 for r in shown),
        "prices": len({r[:2] for r in shown}),
        "items": len({r[0] for r in shown}),
        "missed": len(opportunities - shown),
        "later": len(shown) - first,
        "peak_keys": peak,
    }


def ceiling(pages, cap, phase=None):
    """Hindsight one-to-one assignment of each possible success to available checks."""
    options = defaultdict(list)
    for t, page in enumerate(pages):
        for row in page:
            if successful(t, row, phase):
                options[row].extend(range(t * cap, (t + 1) * cap))
    matched = {}

    def allocate(row, tried):
        for slot in options[row]:
            if slot in tried:
                continue
            tried.add(slot)
            if slot not in matched or allocate(matched[slot], tried):
                matched[slot] = row
                return True
        return False

    for row in options:
        allocate(row, set())
    return len(matched)


def run(doc, cap=3, phases=(None,), methods=METHODS, subset="all"):
    parts = {}
    total = {m: Counter() for m in methods}
    total["oracle"] = Counter()
    for name, block in doc["blocks"].items():
        scores = {m: Counter() for m in total}
        for group in block["groups"]:
            pages = ready(group, subset)
            for phase in phases:
                scores["oracle"]["unique"] += ceiling(pages, cap, phase)
                for m in methods:
                    scores[m].update(evaluate(pages, len(group[1][0]), m, cap, phase))
        parts[name] = scores
        for method, counts in total.items():
            counts.update(scores[method])
    return total, parts


def validate(doc):
    refs = sources()
    need(set(doc) == {"inputs", "license", "blocks"})
    need(doc["inputs"] == [CLOCK_ID, terms.PIN, PLAN_ID] and doc["license"] == CREDIT)
    need(set(doc["blocks"]) == set(refs))
    audit = Counter()
    for name, block in doc["blocks"].items():
        need(set(block) == {"audit", "groups"})
        dates = [date.fromisoformat(r["day"]) for _, r in refs[name]]
        counters = block["audit"]
        need(set(counters) == {"unique", "ambiguous", "enrolled", "branches"})
        need(all(type(n) is int and n >= 0 for n in counters.values()))
        need(counters["branches"] <= len(block["groups"]) <= 2 * counters["branches"])
        need(counters["enrolled"] >= sum(len(g[1][0]) for g in block["groups"]))
        audit.update(counters)
        for codes, sequence in block["groups"]:
            need(len(sequence) == len(dates) and 0 < len(sequence[0]) <= 20)
            need(len(codes) == len({tuple(x) for x in codes}))
            need(all(len(x) == 3 and all(type(i) is int for i in x) for x in codes))
            need({x[0] for x in codes} == set(range(1 + max(x[0] for x in codes))))
            audit.update(lists=1, items=len(sequence[0]))
            used = set()
            for stamp, row in zip(dates, sequence, strict=True):
                need(len(row) == len(sequence[0]))
                for i, k in enumerate(row):
                    need(type(k) is int and -3 <= k < len(codes))
                    audit["slots"] += 1
                    if k < 0:
                        need(stamp != dates[0])
                        audit[
                            {-1: "missing_branch", -2: "missing_item", -3: "multiple"}[
                                k
                            ]
                        ] += 1
                    else:
                        need(k <= len(used))
                        used.add(k)
                        rank, start, end = codes[k]
                        need(start <= (stamp - dates[0]).days < end)
                        audit[
                            "eligible" if rank <= codes[sequence[0][i]][0] else "over"
                        ] += 1
            need(len(used) == len(codes))
    return audit


def reconcile(scores):
    origin = scores["expiry"]
    for key, entry in scores.items():
        if key == "oracle":
            continue
        need(set(entry) == set(FIELDS))
        need(entry["unique"] <= scores["oracle"]["unique"] <= entry["potential"])
        need(entry["unique"] + entry["missed"] == entry["potential"])
        need(
            entry["checks"]
            == entry["failed"] + entry["repeat_success"] + entry["unique"]
        )
        need(entry["repeat_success"] <= entry["repeat_checks"] <= entry["checks"])
        need(entry["first"] + entry["later"] == entry["unique"])
        need(entry["starts"] <= entry["changed"] <= entry["unique"])
        need(entry["items"] <= entry["prices"] <= entry["unique"])
        if key != "skip":
            need(entry["checks"] == origin["checks"])
    if "skip" in scores:
        need(scores["skip"]["unique"] == scores["seen"]["unique"])
        need(
            scores["skip"]["checks"] + scores["seen"]["repeat_checks"]
            == scores["seen"]["checks"]
        )


def adjacent(doc, cap=3):
    """Exploratory one-restart comparison. Share the same first-round observations."""
    totals = defaultdict(Counter)
    for block in doc["blocks"].values():
        for group in block["groups"]:
            pages = ready(group)
            for previous, current in itertools.pairwise(pages):
                prior = set(previous)
                for parity in (0, 1):
                    failed = {r for r in prior if r[0] % 2 == parity}
                    shown = prior - failed
                    pending = set(current) - shown
                    plans = {
                        "expiry": current,
                        "price": sorted(current, key=lambda r: (r[1], r[3], r[0])),
                        "previous": sorted(current, key=prior.__contains__),
                        "failure_only": [r for r in current if r in failed],
                        "failure_first": sorted(current, key=lambda r: r not in failed),
                        "seen": sorted(current, key=shown.__contains__),
                        "queue_plus_new": sorted(
                            current, key=lambda r: r in prior and r not in failed
                        ),
                    }
                    need(plans["seen"] == plans["queue_plus_new"])
                    for name, plan in plans.items():
                        selected = set(plan[:cap])
                        totals[name].update(
                            pairs=1,
                            initial=len(prior),
                            possible=len(pending),
                            checks=len(selected),
                            fresh=len(selected & pending),
                            repeated=len(selected & shown),
                            retry=len(selected & failed),
                            arrived=len(selected - prior),
                        )
    return dict(totals)


def reversions(doc):
    """Count exact A → B → A returns across eligible observations of each item."""
    returns = 0
    for block in doc["blocks"].values():
        for group in block["groups"]:
            last = {}
            seen = set()
            for page in ready(group):
                for row in page:
                    returns += row in seen and last.get(row[0]) != row
                    last[row[0]] = row
                    seen.add(row)
    return returns


def verify(doc):
    audit = validate(doc)
    need(hashlib.sha256(encode(doc)).hexdigest() == PIN)
    totals, parts = run(doc)
    reconcile(totals)
    for scores in parts.values():
        reconcile(scores)
    return {"audit": audit, "primary": totals, "parts": parts}


def report(doc):
    result = verify(doc)
    result["adjacent"] = adjacent(doc)
    result["reversions"] = reversions(doc)
    for cap in (1, 3, 5):
        for phases in ((None,), PHASES):
            if cap == 3 and phases == (None,):
                continue
            scores, parts = run(doc, cap, phases)
            reconcile(scores)
            result[f"limit-{cap}-phases-{len(phases)}"] = {
                "total": scores,
                "parts": parts,
            }
    for subset in ("after", "lower"):
        scores, _ = run(doc, subset=subset)
        reconcile(scores)
        result[subset] = scores
    return result


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--replay"], ["--report"]))
    doc = json.loads(FILE.read_bytes())
    if sys.argv[1:] == ["--replay"]:
        need(encode(extract()) == encode(doc))
    if sys.argv[1:] == ["--report"]:
        print(encode(report(doc)).decode())
    else:
        scores = verify(doc)
        print(
            encode(
                {
                    "audit": scores["audit"],
                    "unique": {
                        key: v["unique"] for key, v in scores["primary"].items()
                    },
                }
            ).decode()
        )

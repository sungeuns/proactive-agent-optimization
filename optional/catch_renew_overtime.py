"""Recheck actual PromoFull observations strictly after a stated end date.

Only anonymous summary counts are emitted. Non-commercial research, CC BY-NC-SA
3.0 IGO. A later listing cannot establish continuous availability or checkout.
"""

import argparse
import hashlib
import json
from collections import Counter
from datetime import date

from . import catch_renew_panel as source

ROOT = source.ROOT
PLAN = ROOT / "research/catch-renew-overtime-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-overtime.json"
PLANNED = "6eb35bd6733992ab09f0a9c294046c1da60b367169ed72cf5c102e1a23742ce2"
PRIOR = "032a39a4c17112f0a60b9677d7925d096b85334e338f9a9ac02500e782f6bd46"
PIN = "4581e4e232c167ae0e7c06a38dadd3f1905af523b12f376a3abb28a69542c41f"
BLOCKS = (*source.CITY, *source.NETIV)
DAYS = 7
SAME_PRICE = ("exact", "terms_changed", "start_changed", "number_changed")
BUDGET = (*SAME_PRICE, "lower")
METHODS = ("stop", "tomorrow", "first", "twice", "all", "prior", "same", "cap", "event")
# Sensitivity added after the first run recovered 10 then 194 extensions.
EXTRA = ("second", "retry", "number", "same_twice", "all_until_exact", "all_until_cap")
CREDIT = source.CREDIT | {
    "changes": "Non-commercial research only. Anonymous amendment timing and recheck counts derived from the 55 PromoFull editions."
}


def require(ok):
    if not ok:
        raise ValueError("Overtime evidence mismatch")


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def relation(base, row):
    if isinstance(row, str):
        require(row in ("branch", "many", "absent"))
        return row
    if base[0] != row[0]:
        return "lower" if row[0] < base[0] else "higher"
    if base[1] != row[1]:
        return "number_changed"
    if base[2] != row[2]:
        return "start_changed"
    return "exact" if base[4] == row[4] else "terms_changed"


def amendments(path, days):
    """Rebuild the earlier correction population independently of its scorer."""
    last, best = {}, {}
    result = Counter()
    for t, row in enumerate(path):
        if isinstance(row, str) or row[0] > path[0][0]:
            continue
        ident = tuple(row[1:3])
        i = last.get(ident)
        if i is not None:
            old = path[i]
            if row[0] == old[0]:
                result["same_price_event"] += 1
                if row[3] == old[3]:
                    result["unchanged"] += 1
                    result["unchanged_exact"] += relation(old, row) == "exact"
            if row[0] == old[0] and row[3] != old[3]:
                require(row[0] >= best[ident])
                key = "longer" if row[3] > old[3] else "shorter"
                when = (
                    "before"
                    if days[t] < old[3]
                    else "on"
                    if days[t] == old[3]
                    else "after"
                )
                same = relation(old, row) == "exact"
                result[key] += 1
                result[key + "_" + when] += 1
                if same:
                    result[key + "_" + when + "_exact"] += 1
                if t > i + 1:
                    result[key + "_interrupted"] += 1
                if days[t] - days[i] > t - i:
                    result[key + "_date_gap"] += 1
                if when == "after":
                    earlier = [
                        p
                        for p in path[:i]
                        if relation(old, p) == "exact" and p[3] > days[t]
                    ]
                    result[key + "_after_covered_earlier"] += bool(earlier)
                if days[-1] > old[3]:
                    result[key + "_followable"] += 1
                    k = next(j for j in range(i + 1, len(days)) if days[j] > old[3])
                    result[key + "_first_post_exact"] += (
                        relation(old, path[k]) == "exact"
                    )
                    result[key + "_any_post_exact"] += any(
                        relation(old, x) == "exact" for x in path[k:]
                    )
        best[ident] = min(row[0], best.get(ident, row[0]))
        last[ident] = t
    return result


def schedule(method, path, days, post):
    """Return full checks, summary rows, failed calendar attempts, prior rows.

    Released panel dates are observable. Summary strategies see only a unique
    price and optionally its promotion number/start. No look-ahead to its terms.
    """
    base = path[0]
    end = base[3]
    if method == "stop" or days[-1] <= end:
        return [], 0, 0, 0
    if method == "tomorrow":
        if not post or days[post[0]] != end + 1:
            return [], 0, 1, 0
        return post[:1], 0, 0, 0
    if method in ("first", "twice", "all"):
        return post[: {"first": 1, "twice": 2, "all": len(post)}[method]], 0, 0, 0
    if method == "prior":
        t = max(i for i, d in enumerate(days) if d < end)
        known = path[t]
        use = post and relation(base, known) == "exact" and known[3] > days[post[0]]
        return post[:1] if use else [], 0, 0, t
    if method == "second":
        return post[1:2], 0, 0, 0
    if method == "retry":
        # Only a genuinely missing/ambiguous first response earns a retry.
        failed_first = post and isinstance(path[post[0]], str)
        return post[:2] if failed_first else post[:1], 0, 0, 0
    if method in ("all_until_exact", "all_until_cap"):
        for n, t in enumerate(post, 1):
            kind = relation(base, path[t])
            if kind == "exact" if method == "all_until_exact" else kind in BUDGET:
                return post[:n], 0, 0, 0
        return post, 0, 0, 0
    require(method in ("cap", "same", "event", "number", "same_twice"))
    chosen = []
    for n, t in enumerate(post, 1):
        row = path[t]
        if isinstance(row, str):
            continue
        if (
            (method == "cap" and row[0] <= base[0])
            or (method in ("same", "same_twice") and row[0] == base[0])
            or (method == "event" and row[:3] == base[:3])
            or (method == "number" and row[:2] == base[:2])
        ):
            chosen.append(t)
            if (
                method != "same_twice"
                or len(chosen) == 2
                or relation(base, row) == "exact"
            ):
                return chosen, n, 0, 0
    return chosen, len(post), 0, 0


def score(path, days):
    source.validate_path(path, days)
    end = path[0][3]
    base = path[0]
    result = Counter(enrolled=1)
    if end >= days[-1]:
        result["censored"] = 1
        return {"window": result}
    post = [i for i, d in enumerate(days) if end < d <= end + DAYS]
    complete = days[-1] >= end + DAYS
    result["eligible"] = 1
    result["full_span" if complete else "short_span"] = 1
    result["possible_days"] = min(days[-1] - end, DAYS)
    result["published"] = len(post)
    result["full_coverage"] = len(post) == DAYS
    result["no_next_day"] = not post or days[post[0]] != end + 1
    kinds = {t: relation(base, path[t]) for t in post}
    result["first_" + (kinds[post[0]] if post else "no_panel")] = 1
    for v in kinds.values():
        result["observed_" + v] += 1
    exact = [t for t, v in kinds.items() if v == "exact"]
    affordable = [t for t, v in kinds.items() if v in BUDGET]
    result["exact"] = bool(exact)
    result["affordable"] = bool(affordable)
    result["same_price"] = any(v in SAME_PRICE for v in kinds.values())
    notice = None
    if exact:
        proof = exact[0]
        result["day_" + str(days[proof] - end)] = 1
        result["exact_first_" + kinds[post[0]]] = 1
        extension = [
            d
            for d, x in zip(days, path, strict=True)
            if d <= end and relation(base, x) == "exact" and x[3] > days[proof]
        ]
        notice = (
            "before"
            if extension and extension[0] < end
            else "on"
            if extension
            else "after"
        )
        result["known_" + notice] = 1
        if days[proof] > proof:
            result["gap_before_proof"] = 1
        if any(relation(base, x) != "exact" for x in path[1:proof]):
            result["broken_before_proof"] = 1
        if days[proof] == proof and all(
            relation(base, x) == "exact" for x in path[1:proof]
        ):
            result["daily_exact"] = 1
    out = {"window": result}
    if complete:
        out["span"] = result
    for mode in METHODS + EXTRA:
        chosen, listed, failed, prior = schedule(mode, path, days, post)
        matches = [t for t in chosen if t in exact]
        cheap = [t for t in chosen if t in affordable]
        metrics = Counter(
            reads=len(chosen) + failed,
            failed=failed,
            summaries=listed,
            prior=prior,
            exact=bool(matches),
            late_only=bool(matches and notice == "after"),
            first_exact=bool(matches and matches[0] == exact[0]),
            affordable=bool(cheap),
            first_affordable=bool(cheap and cheap[0] == affordable[0]),
            not_same=sum(t not in exact for t in chosen),
            same_not_exact=sum(
                kinds[t] in SAME_PRICE and t not in exact for t in chosen
            ),
        )
        out[mode] = metrics
        if complete:
            out["span_" + mode] = metrics
    return out


def add(dest, part, n=1):
    for name, tallies in part.items():
        counts = dest.setdefault(name, Counter())
        for key, value in tallies.items():
            counts[key] += n * value


def analyze(block, days, previous):
    require(days[0] == 0 and sorted(set(days)) == days)
    counts = {}
    for path, n in block["paths"]:
        require(type(n) is int and n > 0)
        add(counts, score(path, days) | {"amendments": amendments(path, days)}, n)
    w = counts["window"]
    a = counts["amendments"]
    require(w["enrolled"] == previous["enrolled"] == w["eligible"] + w["censored"])
    require(a["same_price_event"] == a["unchanged"] + a["shorter"] + a["longer"])
    require(a["shorter"] == previous["shorter"] and a["longer"] == previous["longer"])
    require(
        sum(
            v
            for k, v in a.items()
            if k.endswith(("_on_exact", "_before_exact", "_after_exact"))
        )
        == previous["correction_only"]
    )
    if w["eligible"]:
        require(w["exact"] == sum(w["known_" + k] for k in ("before", "on", "after")))
        require(
            w["exact"]
            == counts["all"]["exact"]
            <= w["same_price"]
            <= w["affordable"]
            == counts["cap"]["affordable"]
        )
        require(w["published"] == counts["all"]["reads"])
        require(w["eligible"] == counts["tomorrow"]["reads"])
    return counts


def build(replay=False):
    require(digest(PLAN) == PLANNED and digest(source.FILE) == PRIOR)
    prior = json.loads(source.FILE.read_bytes())
    source.verify(prior)
    if replay:
        require(source.extract() == prior["evidence"])
    manifests = source.sources()
    manifests[source.SENSITIVITY] = manifests["netiv_nov"][3:]
    reports = {}
    for block, files in manifests.items():
        dates = [date.fromisoformat(m["day"]) for _, m in files]
        days = [(d - dates[0]).days for d in dates]
        reports[block] = analyze(
            prior["evidence"][block], days, prior["score"][block]["audit"]
        )
    for label, names in (
        ("city", source.CITY),
        ("netiv", source.NETIV),
        ("primary", BLOCKS),
    ):
        reports[label] = {}
        for block in names:
            add(reports[label], reports[block])
    return {
        "input": PRIOR,
        "plan": PLANNED,
        "license": CREDIT,
        "days": DAYS,
        "exploratory": list(EXTRA),
        "scores": reports,
    }


def verify(replay=False):
    require(digest(OUT) == PIN)
    data = build(replay)
    require(source.encode(data) + b"\n" == OUT.read_bytes())
    return data["scores"]["primary"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    if args.write:
        payload = source.encode(build(args.replay)) + b"\n"
        require(hashlib.sha256(payload).hexdigest() == PIN)
        with OUT.open("xb") as f:
            f.write(payload)
    print(verify(args.replay and not args.write)["window"])


if __name__ == "__main__":
    main()

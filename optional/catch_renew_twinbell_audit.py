"""How much does a follower need to know? Retrospective, no further cart actions."""

import json
import sys
from collections import Counter

from tools import offerwatch_renew_twinbell_choices as choices

from . import catch_renew_twinbell as main
from .catch_renew_readycast import exact, need, old

OUT = main.OUT.with_name("catch-renew-twinbell-audit.json")


def length(obj):
    return len(json.dumps(obj, separators=(",", ":")).encode())


def public_prediction(ceiling, api, qty):
    # Post-hoc rule under the tested shop's strict limits. A positive ceiling
    # can mask zero. Equal partial limits can identify either one pool or two.
    if any(n < q for n, q in zip(api, qty, strict=True)):
        return False
    if any(n == limit for n, limit in zip(api, ceiling, strict=True)):
        return None
    if api[0] == api[1] and sum(qty) > api[0]:
        return None
    return True


def experiment(mode):
    counts = Counter()
    masks = Counter()
    needed = Counter()
    by_ceiling = {str(n): Counter() for n in (1, 2, 3, 4)}
    for req, r, caps, actual in main.shop(main.load(mode)):
        source = r["seller"]
        menu = choices.publish(source)
        need(set(menu) == {"skus", "units", "allowed"})
        masks[",".join(menu["allowed"]) or "none"] += 1
        counts["sellerBytes"] += length(source)
        counts["menuBytes"] += length(menu)
        counts["states"] += 1
        for a, b in main.capture.BOTH:
            valid = actual[a, b]
            total = (a + b) * req["unit"] + 4000
            for budget in (total - 1, total, total + 1):
                answer = choices.choose(
                    menu, list(main.capture.SKUS), a, b, 4000, budget
                )
                verdict = (
                    "short" if not valid else "over" if total > budget else "possible"
                )
                exact(answer, {"total": total, "enough": valid, "verdict": verdict})
                counts["menuTests"] += 1
            counts["orders"] += 1
            # Each prediction that abstains pays for an actual combined check.
            predicted = public_prediction(caps["html"], caps["api"], (a, b))
            if predicted is None:
                needed[str(req["stock"])] += 1
                counts["combined"] += 1
            else:
                counts["errors"] += predicted != valid
            # Exact per-SKU answers plus a single relationship bit suffice
            # only if the source retains a large enough ceiling.
            for n, c in by_ceiling.items():
                ceiling = int(n)
                left = [min(i, ceiling) for i in r["free"]]
                requirements = [a + b] if source["relation"] == "shared" else [a, b]
                # Lower bound proved adequate, proved inadequate, or unresolved.
                reject = any(
                    left[i] < q and left[i] < ceiling
                    for i, q in enumerate(requirements)
                )
                unclear = not reject and any(
                    left[i] < q for i, q in enumerate(requirements)
                )
                safe = not (reject or unclear)
                need(not safe or valid)
                need(not reject or not valid)
                c["abstain"] += unclear
                c["miss"] += valid and not safe
                c["caught"] += valid and safe
    exact(len(masks), 6)
    return {
        "counts": dict(counts),
        "patterns": dict(masks),
        "cartsByStock": dict(needed),
        "byCeiling": {k: dict(v) for k, v in by_ceiling.items()},
    }


def measured():
    raw = main.OUT.read_bytes()
    data = json.loads(raw, object_pairs_hook=old.lab.unique)
    a = experiment("grid")
    exact(a, experiment("mirror"))
    complete_grid = main.grid()
    exact(data["grid"], complete_grid)
    expected = complete_grid["perInstallation"]["ambiguity"]["public"]["cases"]
    return {"perInstallation": a, "ambiguousFromPriorInputs": expected}


if __name__ == "__main__":
    result = measured()
    raw = old.lab.canonical(result)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(raw == OUT.read_bytes())
    print(result)

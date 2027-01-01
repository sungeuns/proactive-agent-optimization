"""Measure limited personal cart probes under falsely complete event declarations."""

import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PLAN = ROOT / "research/catch-renew-blindspot-plan.ko.md"
PLAN_PIN = "b0751eb7b28c45e5c528c0122190e0101568832c3db4b593ca72648a842e4045"
OUT = ROOT / "results/measured/catch-renew-blindspot.json"
PIN = "87d1e74c25437edb7a8b6f40f514666cbecfc49facf5ed4950321d2e8a6ce86a"


def require(ok):
    if not ok:
        raise ValueError("Mismatched synthetic Woo observation")


def schedules(index):
    def active(r, f, j, t):
        if j == (r + f) % 4:
            return False
        seed = hashlib.sha256(f"blindspot-v1:{index}:{r}:{f}:{j}".encode()).digest()
        return seed[0] % 6 < t <= seed[0] % 6 + 1 + seed[1] % 4

    return [
        [sum(1 << j for j in range(4) if active(r, f, j, t)) for f in range(3)]
        for r in range(8)
        for t in range(10)
    ]


def check_row(row, mask):
    state = row["state"]
    require(state["counts"] == [4, 4, 4 - mask[0].bit_count()])
    for j, item in enumerate(state["item"]):
        held = int(j < 4 and not (mask[0] >> j & 1))
        require(item == [95000, True, True, held])
        for z in range(2):
            price = 4000 if j < 4 or mask[z + 1] >> (j - 4) & 1 else 8000
            require(state["rates"][z][j] == price)
            require(
                row["guest"][z][1][j]
                == ([400] if held else [201, 95000, price, 95000 + price])
            )


def validate(doc, index):
    require(
        doc["seed"] == [4, 4, 0] and doc["end"] == [0, 0, 0] and doc["index"] == index
    )
    require(
        doc["versions"]["woocommerce"] == "11.4.1"
        and doc["versions"]["wordpress"] == "7.2"
    )
    checks = [0, 0, 0]
    last = 0
    for row, mask in zip(doc["rows"], schedules(index), strict=True):
        check_row(row, mask)
        state = row["state"]
        require(
            len(state["item"]) == 8
            and len(state["rates"]) == 2
            and all(len(a) == 8 for a in state["rates"])
        )
        require(len(row["guest"]) == 2 and state["at"] >= last)
        last = state["at"]
        for start, carts, end in row["guest"]:
            require(last <= start <= end and len(carts) == 8)
            last = end
            for cart in carts:
                checks[0 if cart == [400] else 1 if cart[-1] <= 100000 else 2] += 1
    return {"rejected": checks[0], "within": checks[1], "over": checks[2]}


def frames(doc, zone):
    """Extract independent public/seller edges and held-out private outcomes."""
    result = []
    for r in range(8):
        episode = []
        previous_stock, previous_fares, prev = 0, (), 0
        for t, row in enumerate(doc["rows"][10 * r : 10 * r + 10]):
            stock = sum(
                1 << j
                for j, fields in enumerate(row["state"]["item"])
                if fields[3] == 0
            )
            fares = row["state"]["rates"][zone]
            ok = sum(
                1 << j
                for j, c in enumerate(row["guest"][zone][1])
                if c[0] == 201 and c[-1] <= 100000
            )
            if t:
                free = stock & ~previous_stock
                down = sum(1 << j for j in range(8) if fares[j] < previous_fares[j])
                onset = ok & ~prev
                require(free | down == onset and not (free & down))
                cheap = sum(
                    1 << j for j, fee in enumerate(fares) if 95000 + fee <= 100000
                )
                episode.append((free, down, stock, ok, onset, cheap))
            else:
                require(ok == 0)
            previous_stock, previous_fares, prev = stock, fares, ok
        require(sum(t[4].bit_count() for t in episode) == 6)
        result.append(tuple(episode))
    return tuple(result)


MASKS = tuple(
    i | j << 4
    for i in range(16)
    if i.bit_count() == 2
    for j in range(16)
    if j.bit_count() == 2
)
METHODS = (
    "trust",
    "round",
    "fill",
    "probe",
    "learn",
    "learnfill",
    "stock",
    "stockfill",
    "rates",
    "complete",
    "unlimited",
    "recent",
    "recentstock",
)
# All counts summed over the 2 profiles, 8 rounds, 216 declaration gaps and 8 starts.
FIELDS = (
    "hits",
    "stock",
    "fare",
    "first",
    "early",
    "later",
    "tries",
    "other",
    "probes",
    "rejects",
    "over",
    "promoted",
    "false_promoted",
    "obsolete",
    "hidden_hits",
    "found_again",
)
RUNS = 216 * 8


def walk(episodes, method, cap, missing, start, swap=False, trace=None):
    """Run one profile without the other profile's observations or omission map."""
    require(
        method in METHODS
        and cap in (1, 2, 4)
        and 0 <= start < 8
        and missing in MASKS
        and swap in (False, True, "drop")
    )
    private_only = method in ("round", "unlimited")
    has_stock = method in ("stock", "stockfill", "rates", "recentstock")
    recent = method in ("recent", "recentstock")
    rates = method == "rates"
    learn = method in ("learn", "learnfill", "stock")
    probes = method not in ("trust", "complete", "rates")
    one = method in ("probe", "learn", "stock")
    if method == "unlimited":
        cap = 8
    if method == "complete":
        missing = 0
    order = [1 << ((start + j) % 8) for j in range(8)]
    rank = {item: i for i, item in enumerate(order)}
    learned = prior_pushed = 0
    hits = held_hits = first = early = tries = other = explore = blocked = 0
    promoted = bad = obsolete = hidden = again = 0
    for r, episode in enumerate(episodes):
        if swap and r == 4 and method != "complete":
            missing = 255 if swap == "drop" else missing ^ 255
            obsolete = (learned & ~missing).bit_count()
        todo = 255
        queued = announced = 0
        for t, (free, down, stock, ok, onset, cheap) in enumerate(episode, 1):
            # Missing affects the incoming feed and post-decision scoring only.
            push = 0 if private_only else (free | down) & ~missing
            announced |= push
            queued |= push
            eligible = todo
            before = learned
            if has_stock:
                eligible &= stock
                queued |= free
                if rates:
                    queued |= down
                    eligible &= cheap
                if learn or recent:
                    learned |= free & ~push
            if recent:
                learned &= ~push
            selected = []
            priority = queued & eligible
            if priority:
                for b in order:
                    if b & priority:
                        selected.append(b)
                        eligible ^= b
                        if len(selected) == cap:
                            break
            triggered = len(selected)
            if learn and len(selected) < cap and (learned & eligible):
                for b in order:
                    if b & learned & eligible:
                        selected.append(b)
                        eligible ^= b
                        if len(selected) == cap:
                            break
            diagnostic = len(selected)
            if recent:
                eligible &= ~(announced | prior_pushed)
            if probes and len(selected) < cap and eligible:
                for b in order:
                    if b & eligible:
                        selected.append(b)
                        if one or len(selected) == cap:
                            break
            if selected:
                if len(selected) > 1:
                    selected.sort(key=rank.__getitem__)
                for b in selected:
                    order.remove(b)
                    order.append(b)
            # Only now disclose private outcomes for the selected products.
            picked = sum(selected)
            queued &= ~picked
            success = picked & ok
            todo &= ~success
            if learn or recent:
                learned |= success & ~announced
            new = learned & ~before
            promoted += new.bit_count()
            bad += (new & ~missing).bit_count()
            count = success.bit_count()
            hits += count
            held_hits += (success & 15).bit_count()
            first += (success & onset).bit_count()
            if r < 4:
                early += count
            tries += len(selected)
            other += len(selected) - triggered
            explore += len(selected) - diagnostic
            blocked += (picked & ~stock).bit_count()
            hidden += (success & missing).bit_count()
            again += (success & missing & before).bit_count()
            if trace is not None:
                trace.append([r, t, push, picked, success, learned, ok])
        prior_pushed = announced
    return (
        hits,
        held_hits,
        hits - held_hits,
        first,
        early,
        hits - early,
        tries,
        other,
        explore,
        blocked,
        tries - hits - blocked,
        promoted,
        bad,
        obsolete,
        hidden,
        again,
    )


def summarize(duo, method, cap, swap=False):
    totals = [0] * len(FIELDS)
    # Each pair of omissions (stock, one shipping zone) occurs six times over
    # the Cartesian product. Additive metrics require no cross-guest simulation.
    compact = method in ("complete",)
    for episodes in duo:
        for mask in MASKS[:1] if compact else MASKS:
            for start in range(8):
                values = walk(episodes, method, cap, mask, start, swap)
                for j, n in enumerate(values):
                    totals[j] += n * (216 if compact else 6)
    out = dict(zip(FIELDS, totals, strict=True))
    require(
        out["hits"] <= 96 * RUNS
        and out["tries"] <= 144 * (8 if method == "unlimited" else cap) * RUNS
    )
    return out


def package(raw):
    require(len(raw) == 2 and digest(PLAN.read_bytes()) == PLAN_PIN)
    measured = [validate(doc, i) for i, doc in enumerate(raw)]
    results = {}
    examples = {}
    for i, doc in enumerate(raw):
        profiles = (frames(doc, 0), frames(doc, 1))
        for swap in [False] if i == 0 else [False, True, "drop"]:
            title = (
                "drop"
                if swap == "drop"
                else "changed"
                if swap
                else ("replica" if i else "primary")
            )
            summary = {}
            for cap in (1, 2, 4):
                cells = {}
                for method in METHODS:
                    if method == "unlimited" and cap > 1:
                        cells[method] = summary["1"][method]
                    elif swap and (
                        method == "complete"
                        or (swap is True and method in ("round", "unlimited"))
                    ):
                        cells[method] = results["replica"][str(cap)][method]
                    else:
                        cells[method] = summarize(profiles, method, cap, swap)
                summary[str(cap)] = cells
            results[title] = summary
            examples[title] = {}
            for method in METHODS:
                trace = []
                walk(profiles[0], method, 2, 0x33, 0, swap, trace)
                examples[title][method] = trace
    return {
        "posthoc": ["recent", "recentstock", "drop"],
        "sources": sources(),
        "raw": raw,
        "measured": measured,
        "runs": RUNS,
        "results": results,
        "example": examples,
        "raw_sha256": digest(encode(raw)),
    }


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sources():
    return {
        str(p.relative_to(ROOT)): digest(p.read_bytes())
        for p in (
            PLAN,
            HERE / "catch_renew_blindspot_live.py",
            HERE / "catch_renew_blindspot.php",
            HERE / "catch_renew_blindspot_run.sh",
            HERE / "woo/runtime.py",
            HERE / "woo/bootstrap.php",
            HERE / "woo/patch.php",
        )
    }


def encode(doc):
    return (json.dumps(doc, separators=(",", ":"), allow_nan=False) + "\n").encode()


def read():
    payload = OUT.read_bytes()
    require(digest(payload) == PIN)
    return json.loads(payload)


def audit(doc):
    require(encode(doc) == encode(package(doc["raw"])))
    return {
        k: {m: round(x["hits"] / RUNS, 3) for m, x in v["2"].items()}
        for k, v in doc["results"].items()
    }


if __name__ == "__main__":
    if len(sys.argv) == 1:
        print(audit(read()))
    elif sys.argv[1:] == ["--from-raw"]:
        sys.stdout.buffer.write(
            encode(package(json.loads(sys.stdin.buffer.read(1048576))))
        )
    elif sys.argv[1:] == ["--rebuild"]:
        sys.stdout.buffer.write(encode(package(read()["raw"])))
    else:
        raise SystemExit(
            "Usage: python3 -B -m optional.catch_renew_blindspot [--rebuild | --from-raw]"
        )

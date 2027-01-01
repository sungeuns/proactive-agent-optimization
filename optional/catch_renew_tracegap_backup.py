"""Post-hoc erasure replay of two-bit public-board observations at a fixed cap."""

import json
from collections import Counter
from itertools import combinations

from . import catch_renew_tracegap as trace
from .catch_renew_tracegap import check, same

SKUS = tuple(trace.plan.SKUS)
MIDDLE = (2, 3, 4, 5)
WIDTH = 16
REVOKED = "OW-G"


def sample(row):
    unit, shipping, fee, stock, held = row
    check(
        all(type(x) is int and x >= 0 for x in row) and unit > 0,
        "invalid public observation",
    )
    return unit + shipping + fee, stock > held


def pack(rows, caps):
    """SKU order is fixed externally. Low bit is availability, high bit is over."""
    check(set(rows) == set(caps) == set(SKUS), "board membership")
    value = 0
    for i, sku in enumerate(SKUS):
        price, available = sample(rows[sku])
        high = price > caps[sku]
        value |= (int(available) | (int(high) << 1)) << (2 * i)
    return value.to_bytes(WIDTH, "little")


def frame(value):
    check(type(value) is bytes and len(value) == WIDTH, "frame length")
    return int.from_bytes(value, "little")


def observe(bench):
    # Only r1 and this revision are needed to encode each frame. The additional
    # parity experiment assumes the accumulator survives and closes after r5.
    frames = {}
    parity = 0
    for rev, entry in zip(range(1, 7), bench, strict=True):
        board = entry["board"]["result"]
        same(
            [board[k] for k in ("zone", "quantity", "currency")],
            ["04524", 1, "KRW"],
            "scope",
        )
        rows = board["rows"]
        if rev == 1:
            check(all(sample(r)[1] for r in rows.values()), "registration")
            caps = {k: sample(r)[0] for k, r in rows.items()}
        frames[rev] = pack(rows, caps)
        if rev in MIDDLE:
            parity ^= frame(frames[rev])
        if rev == 6:
            final = {k: sample(r) for k, r in rows.items()}
    return caps, final, frames, parity.to_bytes(WIDTH, "little")


def recover(saved, parity):
    """Only a known erasure is repairable. The caller supplies trusted frames."""
    check(all(type(k) is int and k in MIDDLE for k in saved), "revision")
    result = dict(saved)
    remainder = frame(parity) if parity is not None else 0
    for payload in saved.values():
        remainder ^= frame(payload)
    missing = set(MIDDLE) - saved.keys()
    if parity is not None:
        if not missing:
            check(remainder == 0, "inconsistent parity")
        elif len(missing) == 1:
            result[missing.pop()] = remainder.to_bytes(WIDTH, "little")
    return result


def decide(codes):
    """Scan backwards to the latest decisive observation, including gaps."""
    for code in reversed(codes):
        if code is None:
            return "hold"
        if not code & 1:
            return "no"
        if code & 2:
            return "yes"
    return "no"


def replay(caps, final, saved, parity=None, *, requested_caps=None):
    # No access to r2-r5 prices, carts, or the erased payloads inside replay.
    if requested_caps is not None:
        same(requested_caps, caps, "requires original r1 caps")
    middle = recover(saved, parity)
    statuses = {}
    for idx, sku in enumerate(SKUS):
        if sku == REVOKED:
            continue
        cost, stock = final[sku]
        codes = [
            (middle[r][idx // 4] >> (2 * (idx % 4))) & 3 if r in middle else None
            for r in MIDDLE
        ]
        statuses[sku] = decide(codes) if stock and cost <= caps[sku] else "no"
    return statuses


def checkpoint(stream):
    """Alternative if only r6 eligibility matters and every update was observed."""
    bits = 0
    for revision, (actual, payload) in zip(MIDDLE, stream, strict=True):
        same(actual, revision, "out of sequence")
        pairs = frame(payload)
        for i in range(len(SKUS)):
            code = (pairs >> (2 * i)) & 3
            if not code & 1:
                bits &= ~(1 << i)
            elif code & 2:
                bits |= 1 << i
    return bits.to_bytes(8, "little")


def from_checkpoint(caps, final, payload):
    check(type(payload) is bytes and len(payload) == 8, "r5 checkpoint")
    bits = int.from_bytes(payload, "little")
    return {
        sku: "yes"
        if bits & (1 << i) and final[sku][1] and final[sku][0] <= caps[sku]
        else "no"
        for i, sku in enumerate(SKUS)
        if sku != REVOKED
    }


def corrupt(caps, final, frames, parity, truth):
    # A missing revision AND a silent parity fault. Recovery alone cannot
    # distinguish these outcomes from a clean reconstruction.
    total = Counter()
    for lost in MIDDLE:
        saved = {r: frames[r] for r in MIDDLE if r != lost}
        for bit in range(WIDTH * 8):
            altered = (frame(parity) ^ (1 << bit)).to_bytes(WIDTH, "little")
            counts = score(replay(caps, final, saved, altered), truth)
            total.update(
                trials=1, anyFp=int(counts["fp"] > 0), anyFn=int(counts["fn"] > 0)
            )
    return total


def score(statuses, truth):
    same(sorted(statuses), sorted(set(SKUS) - {REVOKED}), "withdrawal")
    check(all(s in ("yes", "no", "hold") for s in statuses.values()), "status")
    counts = Counter(targets=len(truth), tp=0, tn=0, fp=0, fn=0, held=0, heldTargets=0)
    for k, v in statuses.items():
        if v == "hold":
            counts["held"] += 1
            counts["heldTargets"] += int(k in truth)
        elif v == "yes":
            counts["tp" if k in truth else "fp"] += 1
        else:
            counts["fn" if k in truth else "tn"] += 1
    return counts


def checked(mode):
    shop = trace.load(mode)
    stats = iter(shop["metrics"])
    trace.wave.probe(shop["warm"], ("cart", ["OW-A"]), "warm", stats, Counter())
    history, _, proof = trace.s.bench(shop["bench"], mode == "repeat", stats)
    truth = set(trace.s.choose(history, 1, "history"))
    caps, final, frames, parity = observe(shop["bench"])
    same(caps, history[0], "r1 cap")
    same(
        {k: v if available else None for k, (v, available) in final.items()},
        history[-1],
        "r6 quote",
    )
    return caps, final, frames, parity, truth, proof


def losses():
    for count in range(len(MIDDLE) + 1):
        yield from combinations(MIDDLE, count)


def compute():
    counts = {}
    requests = Counter()
    checkpoint_counts = {"intact": Counter(), "staleR3": Counter()}
    faults = Counter()
    for mode in ("first", "repeat"):
        caps, final, frames, parity, truth, proof = checked(mode)
        faults.update(corrupt(caps, final, frames, parity, truth))
        for name, copies in (("intact", frames), ("staleR3", {**frames, 3: frames[2]})):
            snapshot = checkpoint((r, copies[r]) for r in MIDDLE)
            checkpoint_counts[name].update(
                score(from_checkpoint(caps, final, snapshot), truth)
            )
        for kind in ("guest", "public"):
            requests[kind] += proof[kind]["requests"]
        for missing in losses():
            key = "".join(map(str, missing)) or "intact"
            saved = {r: frames[r] for r in MIDDLE if r not in missing}
            pair = counts.setdefault(key, {"basic": Counter(), "parity": Counter()})
            for name, extra in (("basic", None), ("parity", parity)):
                status = replay(caps, final, saved, extra)
                pair[name].update(score(status, truth))
    return {
        "requests": requests,
        "bytesPerRevision": WIDTH,
        "lost": counts,
        "checkpoint": checkpoint_counts,
        "parityFaults": faults,
    }


if __name__ == "__main__":
    print(json.dumps(compute(), indent=2))

"""Enumerate all missing-drop subsets and test extra display delays on observed frames."""

from collections import Counter

from .lantern_flash_trial import (
    LOSS,
    ROOT,
    SAMPLES,
    canonical,
    exact,
    load,
    need,
    prior,
    verify,
)

OUT = ROOT / "results/lantern-flash-loss.json"
DELAYS = (0, 100, 200, 250, 300, 400, 500, 600, 700)


def lines(record):
    # Bit n always refers to the same watch. Use cart totals only.
    rows = record["rows"]
    totals = [
        [int(x[1]["cart"]["totals"]["total_price"]) for x in r["truth"]] for r in rows
    ]
    n = len(prior.CAPS)
    all_bits = (1 << (len(SAMPLES) * n)) - 1
    allowed = []
    equal = []
    for row in totals:
        allowed.append(
            sum(
                1 << (i * n + j)
                for i, p in enumerate(row)
                for j, b in enumerate(prior.CAPS)
                if p <= b
            )
        )
        equal.append(
            sum(
                1 << (i * n + j)
                for i, p in enumerate(row)
                for j, b in enumerate(prior.CAPS)
                if p == b
            )
        )
    notices = []
    for i in range(1, len(rows)):
        lower = sum(
            ((1 << n) - 1) << (j * n)
            for j in range(len(SAMPLES))
            if totals[i][j] < totals[i - 1][j]
        )
        target = allowed[i] & ~allowed[i - 1]
        need(target & ~lower == 0)
        if not rows[i]["notice"][1]:
            need(not lower)
            continue
        notices.append((i + 1, lower, target, allowed[i], equal[i]))
    return notices, all_bits ^ allowed[0]


def evaluate(model, lost, by_cap=False):
    events, above = model
    n = len(prior.CAPS)
    expected = 0
    strict = reset = current = wrong = pair = 0
    previous = 0
    cap_scores = Counter()
    for seq, drop, goal, inside, equal in events:
        expected += goal.bit_count()
        if seq in lost:
            if by_cap:
                for j, b in enumerate(prior.CAPS):
                    cap_scores[(b, "lost")] += sum(
                        (goal >> (i * n + j)) & 1 for i in range(len(SAMPLES))
                    )
            previous = seq
            continue
        guesses = (above | equal) & drop & inside
        above = (above & ~drop) | (drop & ~inside)
        strict += int(not previous) * goal.bit_count()
        reset += int(previous != seq - 1) * goal.bit_count()
        current += (guesses & goal).bit_count()
        wrong += (guesses & ~goal).bit_count()
        pair += goal.bit_count()
        if by_cap:
            for j, b in enumerate(prior.CAPS):
                mask = sum(1 << (i * n + j) for i in range(len(SAMPLES)))
                cap_scores[(b, "delivered")] += (mask & goal).bit_count()
                cap_scores[(b, "current")] += (mask & guesses & goal).bit_count()
                cap_scores[(b, "wrong")] += (mask & guesses & ~goal).bit_count()
    need(expected == 250 and strict <= reset <= pair and current <= pair <= expected)
    if by_cap:
        return {
            str(b): [
                cap_scores[(b, k)] for k in ("delivered", "lost", "current", "wrong")
            ]
            for b in prior.CAPS
        }
    return Counter(
        strict=strict,
        reset=reset,
        current=current,
        wrong=wrong,
        pair=pair,
        never=expected - pair,
        patterns=1,
    )


def study():
    records = [load(i) for i in (False, True)]
    reports = [verify(rec, bool(i)) for i, rec in enumerate(records)]
    model = lines(records[0])
    exact(model, lines(records[1]))
    numbers = [r[0] for r in model[0]]
    need(len(numbers) == 14 and set(LOSS) <= set(numbers))
    grouped = [Counter() for _ in range(15)]
    limits = [[250, 0] for _ in range(15)]
    for mask in range(1 << len(numbers)):
        lost = {v for i, v in enumerate(numbers) if mask & (1 << i)}
        scores = evaluate(model, lost)
        n = len(lost)
        grouped[n].update(scores)
        low, high = limits[n]
        limits[n] = [min(low, scores["pair"]), max(high, scores["pair"])]
    selected = evaluate(model, LOSS)
    exact(selected["pair"], reports[0]["counts"]["ready"])
    extra = {}
    for name, report in zip(["once", "repeat"], reports, strict=True):
        margins = [p[-1] for entry in report["trace"] for p in entry["panels"]]
        extra[name] = {str(delay): sum(v > delay for v in margins) for delay in DELAYS}
    return {
        "drop_seq": numbers,
        "fixed": selected,
        "caps": evaluate(model, LOSS, True),
        "losses": grouped,
        "pair_min_max": limits,
        "delay_ms": extra,
    }


if __name__ == "__main__":
    result = study()
    exact(canonical(result) == OUT.read_bytes(), True)
    print(
        result["fixed"],
        result["losses"][4],
        result["pair_min_max"][4],
        result["delay_ms"],
    )

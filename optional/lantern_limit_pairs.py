"""Post hoc sensitivity to pairing 32 pinned paragraphs, with no further inference.

Each ordered pair is a separate hypothetical grant. Only the interpretation and
the one-cart amount check are modeled. Nothing is sent, timed or displayed.
"""

from collections import Counter
from itertools import product

from tools.lantern_limit_text import parse_limit

from . import lantern_limit as evidence
from . import lantern_limit_run as run

READER = "tools/lantern_limit_text.py"
N = 16


def first_model(doc):
    """Use one answer per text from the model arm of the release block only."""
    rows = doc["rows"][:N]
    run.require(len(rows) == N, "Incomplete release block")
    answers = {2: [], 0: []}
    missing = set()
    for i, row in enumerate(rows):
        run.require(
            row["kind"] == "release"
            and row["before"]["limit"] == 2
            and row["after"]["limit"] == 0,
            "Unexpected release block",
        )
        baseline = row["baseline"]["model"]
        wake = row["arms"]["model"]
        [(old, _)] = baseline["model"]
        if wake["status"] == "inactive":
            run.require(old == "unsure" and not wake["model"], "Spurious inactive wake")
            missing.add(str(i))
            new, _ = doc["withheld"][str(i)]
        else:
            run.require(old != "unsure", "Wake after abstention")
            [(new, _)] = wake["model"]
        answers[2].append(run.ANSWER[old])
        answers[0].append(run.ANSWER[new])
    run.require(set(doc["withheld"]) == missing, "Unmatched withheld answers")
    return answers


def readings(doc):
    """Lists for each true cap, in the original within-label order."""
    run.require(
        doc["sources"][READER] == run.e.sha(READER)
        and doc["sources"][run.INPUT] == run.INPUT_PIN
        and doc["sources"]["optional/lantern_limit_run.py"]
        == run.e.sha("optional/lantern_limit_run.py"),
        "Different reader or text set",
    )
    texts = run.inputs()
    rules = {n: [parse_limit(text) for text in group] for n, group in texts.items()}
    model = first_model(doc)
    hybrid = {
        n: [m if r is None else r for r, m in zip(rules[n], model[n], strict=True)]
        for n in texts
    }
    result = {"rules": rules, "model": model, "hybrid": hybrid}
    for mode in ("marker", "fixed"):
        # Use the recorded controls, including the fixed publisher's replacement
        # wording. Their answers must agree with the actual settings here.
        control = {2: [], 0: []}
        for row in doc["rows"][:N]:
            for n, phase in ((2, "baseline"), (0, "arms")):
                [answer] = row[phase][mode]["caps"]
                run.require(answer == n, "Unfaithful control")
                control[n].append(answer)
        result[mode] = control
    return result


def matching(two, all_units):
    """Sharp bounds for all one-to-one assignments of the two classes."""
    n = len(two)
    a, b = two.count(2), all_units.count(0)
    hits = sum(x == 2 and y == 0 for x, y in zip(two, all_units, strict=True))
    # Put correct new answers opposite incorrect/unknown old answers first
    # to minimize their intersection, or align correct answers to maximize it.
    return {"worst": max(0, a + b - n), "planned": hits, "best": min(a, b)}


def rewrites(all_units):
    """False candidates when only the direction of the planned 0 -> 0 pairs changes."""
    half = len(all_units) // 2
    first, second = all_units[:half], all_units[half:]
    directions = Counter(zip(first, second, strict=True))
    return {"planned": directions[2, 0], "reversed": directions[0, 2]}


def pairs(two, all_units, *, include_self):
    """Enumerate by paragraph identity, even when several readings coincide."""
    population = [(2, answer) for answer in two] + [(0, answer) for answer in all_units]
    totals = Counter()
    for i, j in product(range(len(population)), repeat=2):
        if i == j and not include_self:
            continue
        old, before = population[i]
        new, after = population[j]
        release = old == 2 and new == 0
        totals["opportunities" if release else "negatives"] += 1
        if before is None:
            totals["no_enrollment"] += 1
        elif after is None:
            totals["abstained_on_return"] += 1
        elif (before, after) == (2, 0):
            # Both study budgets trigger precisely on an inferred 2 -> 0.
            # If the current cap is actually two, the bill is 5,000 won higher.
            totals["carts"] += 1
            if new == 2:
                totals["blocked"] += 1
            elif release:
                totals["hits"] += 1
            else:
                totals["false_alerts"] += 1
    totals["missed"] = totals["opportunities"] - totals["hits"]
    return totals


def main():
    for mode, answers in readings(evidence.load()).items():
        two, all_units = answers[2], answers[0]
        print(mode, "2→0 matching", matching(two, all_units))
        print("  0→0 false candidates", rewrites(all_units))
        for n, values in answers.items():
            print("  true cap", n, "read as", dict(Counter(values)))
        for same in (False, True):
            stats = pairs(two, all_units, include_self=same)
            print(
                "  including same text" if same else "  different texts",
                " ".join(
                    f"{key}={stats[key]}"
                    for key in (
                        "opportunities",
                        "hits",
                        "missed",
                        "negatives",
                        "false_alerts",
                        "carts",
                        "blocked",
                        "no_enrollment",
                        "abstained_on_return",
                    )
                ),
            )


if __name__ == "__main__":
    main()

"""Compare two separate alert paths with their observed combination, offline."""

import json
import sys
from pathlib import Path

if __package__:
    from . import offerwatch_renew_postmark as diagnose
else:
    from importlib.util import module_from_spec, spec_from_file_location

    # Isolated Python does not add the script directory to sys.path.
    here = Path(__file__).resolve()
    sibling = here.with_name(
        "diagnose.py" if here.name == "compare.py" else "offerwatch_renew_postmark.py"
    )
    spec = spec_from_file_location("diagnose", sibling)
    diagnose = module_from_spec(spec)
    spec.loader.exec_module(diagnose)


def _cases(raw, names):
    """Validate every input row, even if not selected for comparison."""
    targets, observed, cases = {}, set(), {}
    for number, line in enumerate(diagnose._lines(raw), 2):
        row = diagnose._parse(line, number)
        case, route = row["case"], row["route"]
        target = (row["expected"], row["saved_ms"], row["deadline_ms"])
        if targets.setdefault(case, target) != target:
            raise ValueError(f"Line {number} - inconsistent case target or timing")
        if (case, route) in observed:
            raise ValueError(f"Line {number} - duplicate case and route")
        observed.add((case, route))
        if route in names:
            cases.setdefault(case, {})[route] = row
    if not set(names).issubset({route for _, route in observed}):
        raise ValueError("Check the three route names")
    for case, group in cases.items():
        yield targets[case][0], group


def _outcome(row, expected, counts):
    # A missing row has the same evidence as an unknown screen.
    screen = row["screen"] if row else "unknown"
    counts["carts"] += int(row is not None and row["cart_ms"] is not None)
    if expected == "0":
        counts["wrong"] += int(screen == "shown")
        counts["negative_unknown"] += int(screen == "unknown")
    if expected != "1":
        return None
    success = diagnose._observe(diagnose._stats(), row) if row else None
    counts["correct"] += int(success is True)
    counts["unknown"] += int(success is None)
    return success


def compare(
    raw: bytes, early="d_early.html", late="b_late.html", joined="e_joined.html"
):
    """Score matched observations. The union is a reference, never a delivery."""
    names = early, late, joined
    if not all(type(n) is str for n in names) or len(set(names)) != 3:
        raise ValueError("Choose three distinct routes")
    routes = {
        name: dict.fromkeys(
            ("correct", "unknown", "wrong", "negative_unknown", "carts"), 0
        )
        for name in names
    }
    totals = {"expected": 0, "negative": 0, "unlabelled": 0}
    pair = dict.fromkeys(("both", "early_only", "late_only", "neither", "unknown"), 0)
    triple = dict.fromkeys(
        (
            "comparable",
            "unknown",
            "early",
            "late",
            "either",
            "joined",
            "gained",
            "lost",
            "joined_only",
            "either_only",
        ),
        0,
    )
    deltas = []
    for expected, rows in _cases(raw, names):
        totals[{"1": "expected", "0": "negative", "": "unlabelled"}[expected]] += 1
        a, b, c = (_outcome(rows.get(n), expected, routes[n]) for n in names)
        if expected != "1":
            continue
        if a and c:
            deltas.append(rows[early]["shown_ms"] - rows[joined]["shown_ms"])
        if a is None or b is None:
            pair["unknown"] += 1
        else:
            pair[("neither", "late_only", "early_only", "both")[2 * a + b]] += 1
        if None in (a, b, c):
            triple["unknown"] += 1
            continue
        triple["comparable"] += 1
        triple["early"] += a
        triple["late"] += b
        triple["either"] += a or b
        triple["joined"] += c
        triple["gained"] += c and not a
        triple["lost"] += a and not c
        triple["joined_only"] += c and not (a or b)
        triple["either_only"] += (a or b) and not c
    deltas.sort()
    return {
        "early": early,
        "late": late,
        "joined": joined,
        **totals,
        "pair": pair,
        "triple": triple,
        "routes": routes,
        "timing": {
            "comparable": len(deltas),
            "joined_faster": sum(x > 0 for x in deltas),
            "early_faster": sum(x < 0 for x in deltas),
            "tied": deltas.count(0),
            "median_saved_ms": deltas[(len(deltas) - 1) // 2] if deltas else None,
        },
    }


def main():
    if len(sys.argv) not in (2, 5):
        sys.exit("Usage: python3 -I -B -S compare.py FILE [EARLY LATE JOINED]")
    try:
        with Path(sys.argv[1]).open("rb") as source:
            result = compare(source.read(diagnose.LIMIT + 1), *sys.argv[2:])
    except OSError:
        sys.exit("Cannot read input file")
    except UnicodeError:
        sys.exit("Invalid UTF-8")
    except ValueError as error:
        sys.exit(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

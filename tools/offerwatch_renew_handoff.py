"""Count matched timely displays and additional seller POSTs, offline."""

import json
import re
import sys
from pathlib import Path

if __package__:
    from . import offerwatch_renew_postmark as diagnose
else:
    from importlib.util import module_from_spec, spec_from_file_location

    # Load the sibling in the isolated interpreter, including in the small ZIP.
    here = Path(__file__).resolve()
    sibling = here.with_name(
        "diagnose.py" if here.name == "evaluate.py" else "offerwatch_renew_postmark.py"
    )
    spec = spec_from_file_location("diagnose", sibling)
    diagnose = module_from_spec(spec)
    spec.loader.exec_module(diagnose)

HEADER = diagnose.HEADER + ",posts"
STEMS = ("a_primary", "b_always", "c_receipt", "d_reopen", "e_guard")
FORMATS = ("html", "json")
ROUTES = {f"{stem}.{fmt}" for fmt in FORMATS for stem in STEMS}
NUMBER = re.compile(r"0|[1-9][0-9]{0,5}")


def _cases(raw, fmt):
    if type(raw) is not bytes or not 0 < len(raw) <= diagnose.LIMIT:
        raise ValueError("Expected a CSV file of 1 to 2097152 bytes")
    raw = raw.removeprefix(b"\xef\xbb\xbf")
    if not raw.startswith(HEADER.encode()):
        raise ValueError("Check the CSV header, including posts")
    # Reuse the original timing, encoding and line-ending checks.
    lines = diagnose._lines(diagnose.HEADER.encode() + raw[len(HEADER) :])
    targets, observed, selected, cases = {}, set(), set(), {}
    for i, line in enumerate(lines, 2):
        timing, _, posts = line.rpartition(",")
        if not NUMBER.fullmatch(posts):
            raise ValueError(f"Line {i} - invalid posts")
        row = diagnose._parse(timing, i)
        case, route = row["case"], row["route"]
        if route not in ROUTES:
            raise ValueError(f"Line {i} - unknown route")
        target = row["expected"], row["saved_ms"], row["deadline_ms"]
        if targets.setdefault(case, target) != target:
            raise ValueError(f"Line {i} - inconsistent target or timing")
        if (case, route) in observed:
            raise ValueError(f"Line {i} - duplicate case and route")
        observed.add((case, route))
        if route.endswith("." + fmt):
            row["posts"] = int(posts)
            cases.setdefault(case, {})[route] = row
            selected.add(route)
    if len(selected) < 2 or "a_primary." + fmt not in selected:
        raise ValueError("Supply a primary and at least one alternative in this format")
    return sorted(selected), cases


def _outcome(row, expected, stats):
    if row:
        stats["posts"] += row["posts"]
    if expected == "":
        return None
    if expected == "0":
        if not row or row["screen"] == "unknown":
            stats["negative_unknown"] += 1
            return None
        stats["wrong"] += row["screen"] == "shown"
        return False
    value = diagnose._observe(diagnose._stats(), row) if row else None
    stats["correct"] += value is True
    stats["missed"] += value is False
    stats["unknown"] += value is None
    return value


def evaluate(raw: bytes, fmt="html", budget=3):
    """Apply an illustrative extra-POST ceiling per net recovered display."""
    if fmt not in FORMATS or type(budget) is not int or not 0 <= budget <= 999999:
        raise ValueError("Choose html or json and an integer budget from 0 to 999999")
    names, cases = _cases(raw, fmt)
    fields = (
        "posts",
        "correct",
        "missed",
        "unknown",
        "wrong",
        "negative_unknown",
        "common_posts",
        "common_correct",
        "gained",
        "lost",
    )
    routes = {name: dict.fromkeys(fields, 0) for name in names}
    totals = dict.fromkeys(
        (
            "expected",
            "negative",
            "unlabelled",
            "common",
            "common_expected",
            "common_negative",
        ),
        0,
    )
    for group in cases.values():
        expected = next(iter(group.values()))["expected"]
        key = {"1": "expected", "0": "negative", "": "unlabelled"}[expected]
        totals[key] += 1
        outcomes = {n: _outcome(group.get(n), expected, routes[n]) for n in names}
        if None in outcomes.values():
            continue
        totals["common"] += 1
        totals["common_" + key] += 1
        baseline = outcomes[names[0]]
        for n, value in outcomes.items():
            counts = routes[n]
            counts["common_posts"] += group[n]["posts"]
            counts["common_correct"] += value
            counts["gained"] += value and not baseline
            counts["lost"] += baseline and not value
    for counts in routes.values():
        net = counts["gained"] - counts["lost"]
        extra = counts["common_posts"] - routes[names[0]]["common_posts"]
        within = (
            net > 0
            and extra <= budget * net
            and totals["common_negative"] > 0
            and counts["lost"] == 0
            and counts["wrong"] == 0
        )
        counts.update(net=net, extra=extra, within=within)
    return {
        "format": fmt,
        "budget": budget,
        "cases": len(cases),
        **totals,
        "routes": routes,
    }


def main():
    if not 2 <= len(sys.argv) <= 4:
        sys.exit("Usage: python3 -I -B -S evaluate.py FILE [html|json [BUDGET]]")
    fmt = sys.argv[2] if len(sys.argv) > 2 else "html"
    limit = sys.argv[3] if len(sys.argv) > 3 else "3"
    if not NUMBER.fullmatch(limit):
        sys.exit("Choose an integer budget from 0 to 999999")
    try:
        with Path(sys.argv[1]).open("rb") as source:
            result = evaluate(source.read(diagnose.LIMIT + 1), fmt, int(limit))
    except OSError:
        sys.exit("Cannot read input file")
    except UnicodeError:
        sys.exit("Invalid UTF-8")
    except ValueError as error:
        sys.exit(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

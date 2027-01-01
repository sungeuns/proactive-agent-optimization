"""Compare paired displays, seller webhook sends and public feed requests offline."""

import json
import re
import sys
from pathlib import Path

if __package__:
    from . import offerwatch_renew_postmark as diagnose
else:
    from importlib.util import module_from_spec, spec_from_file_location

    here = Path(__file__).resolve()
    sibling = here.with_name(
        "diagnose.py" if here.name == "evaluate.py" else "offerwatch_renew_postmark.py"
    )
    spec = spec_from_file_location("diagnose", sibling)
    diagnose = module_from_spec(spec)
    spec.loader.exec_module(diagnose)

TRAFFIC = ("posts", "gets", "get_bytes")
HEADER = diagnose.HEADER + "," + ",".join(TRAFFIC)
STEMS = ("a_guard", "b_fast", "c_slow", "d_history", "e_bridge")
FORMATS = ("html", "json")
ROUTES = {f"{stem}.{fmt}" for fmt in FORMATS for stem in STEMS}
COUNT = re.compile(r"0|[1-9][0-9]{0,5}")
SIZE = re.compile(r"0|[1-9][0-9]{0,8}")


def _parse(line, number):
    parts = line.rsplit(",", len(TRAFFIC))
    if len(parts) != len(TRAFFIC) + 1:
        raise ValueError(f"Line {number} - missing traffic columns")
    row = diagnose._parse(parts[0], number)
    if row["route"] not in ROUTES:
        raise ValueError(f"Line {number} - unknown route")
    for key, value in zip(TRAFFIC, parts[1:], strict=True):
        pattern = SIZE if key == "get_bytes" else COUNT
        if not pattern.fullmatch(value):
            raise ValueError(f"Line {number} - invalid {key}")
        row[key] = int(value)
    if not row["gets"] and row["get_bytes"]:
        raise ValueError(f"Line {number} - response bytes without a GET")
    return row


def _cases(raw, fmt):
    if type(raw) is not bytes or not 0 < len(raw) <= diagnose.LIMIT:
        raise ValueError("Expected a CSV file of 1 to 2097152 bytes")
    raw = raw.removeprefix(b"\xef\xbb\xbf")
    if not raw.startswith(HEADER.encode()):
        raise ValueError("Check the CSV header, including posts,gets,get_bytes")
    lines = diagnose._lines(diagnose.HEADER.encode() + raw[len(HEADER) :])
    targets, seen, names, cases = {}, set(), set(), {}
    for i, line in enumerate(lines, 2):
        row = _parse(line, i)
        case, route = row["case"], row["route"]
        target = row["expected"], row["saved_ms"], row["deadline_ms"]
        if targets.setdefault(case, target) != target:
            raise ValueError(f"Line {i} - inconsistent target or timing")
        if (case, route) in seen:
            raise ValueError(f"Line {i} - duplicate case and route")
        seen.add((case, route))
        if route.endswith("." + fmt):
            cases.setdefault(case, {})[route] = row
            names.add(route)
    return sorted(names), cases


def _outcome(row, expected, counts):
    if row:
        for key in TRAFFIC:
            counts[key] += row[key]
    if expected == "":
        return None
    if expected == "0":
        if not row or row["screen"] == "unknown":
            counts["negative_unknown"] += 1
            return None
        # A display on a negative is always a wrong alert, even for a short flash.
        counts["wrong"] += row["screen"] == "shown"
        return False
    shown = diagnose._observe(diagnose._stats(), row) if row else None
    counts["correct"] += shown is True
    counts["missed"] += shown is False
    counts["unknown"] += shown is None
    return shown


def evaluate(raw: bytes, fmt="html", baseline="a_guard"):
    """Only count gains, losses and traffic differences on fully observed matches."""
    if fmt not in FORMATS or baseline not in STEMS:
        raise ValueError("Choose html or json and a baseline stem")
    base = baseline + "." + fmt
    names, cases = _cases(raw, fmt)
    if len(names) < 2 or base not in names:
        raise ValueError("Supply the baseline and an alternative in this format")
    fields = (
        *TRAFFIC,
        "correct",
        "missed",
        "unknown",
        "wrong",
        "negative_unknown",
        "common_posts",
        "common_gets",
        "common_get_bytes",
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
        values = {n: _outcome(group.get(n), expected, routes[n]) for n in names}
        if None in values.values():
            continue
        totals["common"] += 1
        totals["common_" + key] += 1
        for n, shown in values.items():
            counts = routes[n]
            for k in TRAFFIC:
                counts["common_" + k] += group[n][k]
            counts["common_correct"] += shown
            counts["gained"] += shown and not values[base]
            counts["lost"] += values[base] and not shown

    ref = routes[base]
    complete = (
        totals["common_expected"] > 0
        and totals["common_negative"] > 0
        and totals["common"] == len(cases)
    )
    for counts in routes.values():
        counts["net"] = counts["gained"] - counts["lost"]
        counts["extra"] = (
            counts["common_posts"]
            + counts["common_gets"]
            - ref["common_posts"]
            - ref["common_gets"]
        )
        counts["extra_get_bytes"] = counts["common_get_bytes"] - ref["common_get_bytes"]
        counts["safe"] = complete and counts["lost"] == counts["wrong"] == 0
    return {
        "format": fmt,
        "baseline": baseline,
        "cases": len(cases),
        **totals,
        "routes": routes,
    }


def main():
    if not 2 <= len(sys.argv) <= 4:
        sys.exit("Usage: python3 -I -B -S evaluate.py FILE [html|json [BASELINE]]")
    try:
        with Path(sys.argv[1]).open("rb") as source:
            result = evaluate(source.read(diagnose.LIMIT + 1), *sys.argv[2:])
    except OSError:
        sys.exit("Cannot read input file")
    except UnicodeError:
        sys.exit("Invalid UTF-8")
    except ValueError as error:
        sys.exit(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

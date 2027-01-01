"""Offline cost comparison using disjoint, authorized public quote group counts."""

import argparse
import csv
import io
import json
import re
import sys

THRESHOLDS = (1, 2, 10, 100)


def count(token):
    if not re.fullmatch(r"0|[1-9][0-9]*", token):
        raise ValueError("expected unsigned decimal counts")
    return int(token)


def estimate(stream, marker_checks=1, expected_requests=None):
    """One event and eligibility window per row. No cross-row sharing."""
    if type(marker_checks) is not int or marker_checks < 1:
        raise ValueError("each public quote needs at least one marker recheck")
    reader = csv.reader(stream, strict=True)
    header = next(reader, [])
    if len(header) < 3 or header != [
        "requests",
        "unshareable",
        *[f"group_{i}" for i in range(1, len(header) - 1)],
    ]:
        raise ValueError("expected requests,unshareable,group_1,... in order")
    events = total = private = groups = peak = 0
    bins = {str(t): {"groups": 0, "requests": 0} for t in THRESHOLDS}
    # Accumulate public quotes and the requests each actually serves.
    costs = {
        family: {str(t): [0, 0] for t in THRESHOLDS}
        for family in ("snapshotEvent", "snapshotGroup", "onlineGroup")
    }
    optimal = [0, 0]
    for cells in reader:
        try:
            n, u, *sizes = map(count, cells)
        except ValueError:
            raise ValueError(
                f"row {reader.line_num}: expected unsigned decimal counts"
            ) from None
        if len(cells) != len(header) or n == 0 or u + sum(sizes) != n:
            raise ValueError(
                f"row {reader.line_num}: check width, positive requests and disjoint group totals"
            )
        events += 1
        total += n
        private += u
        for size in sizes:
            if not size:
                continue
            groups += 1
            peak = max(peak, size)
            if size > 1 + marker_checks:
                optimal[0] += 1
                optimal[1] += size
            for threshold in THRESHOLDS:
                key = str(threshold)
                if n - u >= threshold:
                    frozen = costs["snapshotEvent"][key]
                    frozen[0] += 1
                    frozen[1] += size
                if size >= threshold:
                    bins[key]["groups"] += 1
                    bins[key]["requests"] += size
                    batch = costs["snapshotGroup"][key]
                    batch[0] += 1
                    batch[1] += size
                    online = costs["onlineGroup"][key]
                    online[0] += 1
                    # A live service has already paid for the first t-1.
                    online[1] += size - threshold + 1
    if not events:
        raise ValueError("no event rows")
    if expected_requests is not None and (
        type(expected_requests) is not int or total != expected_requests
    ):
        raise ValueError("total requests differ from independent expected count")

    def metrics(public, served):
        direct = total - served
        carts = direct + public
        rechecks = marker_checks * public
        return {
            "individualCarts": direct,
            "publicCarts": public,
            "cartChecks": carts,
            "markerChecks": rechecks,
            "allChecks": carts + rechecks,
            "netChecksSaved": total - carts - rechecks,
        }

    return {
        "events": events,
        "requests": total,
        "unshareable": private,
        "authorizedGroups": groups,
        "largestAuthorizedGroup": peak,
        "atLeast": bins,
        "markerChecksPerPublicQuote": marker_checks,
        "individual": metrics(0, 0),
        "groupCartFloor": private + groups,
        "onePerGroup": metrics(groups, total - private),
        "cheapestSnapshot": metrics(*optimal),
        **{
            family: {key: metrics(*values) for key, values in runs.items()}
            for family, runs in costs.items()
        },
    }


def self_test():
    header = "requests,unshareable,group_1,group_2\n"
    row = estimate(io.StringIO(header + "14,2,10,2\n3,2,1,0\n"), 2, 17)
    if (
        row["groupCartFloor"],
        row["onePerGroup"]["allChecks"],
        row["cheapestSnapshot"]["allChecks"],
        row["snapshotEvent"]["10"]["allChecks"],
        row["snapshotGroup"]["10"]["allChecks"],
        row["onlineGroup"]["10"]["allChecks"],
    ) != (7, 13, 10, 11, 10, 19):
        raise ValueError("cost invariant failed")
    for bad in ("", "1,0,1,1\n", "1,0,0,-1\n", "1,0,1,0,0\n"):
        try:
            estimate(io.StringIO(header + bad))
        except ValueError:
            continue
        raise ValueError("invalid input accepted")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "csv_file", nargs="?", help="UTF-8 counts CSV or - for standard input"
    )
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument(
        "--marker-checks",
        type=int,
        default=1,
        help="extra reads per public quote, minimum 1",
    )
    parser.add_argument(
        "--expected-requests", type=int, help="independent total across all rows"
    )
    args = parser.parse_args()
    if args.self_test:
        if (
            args.csv_file
            or args.expected_requests is not None
            or args.marker_checks != 1
        ):
            parser.error("run --self-test alone")
        self_test()
        print("RelayCart demand self-test passed")
        return
    if not args.csv_file:
        parser.error("provide a counts CSV or run --self-test")
    try:
        if args.csv_file == "-":
            result = estimate(sys.stdin, args.marker_checks, args.expected_requests)
        else:
            with open(args.csv_file, encoding="utf-8-sig", newline="") as f:
                result = estimate(f, args.marker_checks, args.expected_requests)
    except (csv.Error, OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

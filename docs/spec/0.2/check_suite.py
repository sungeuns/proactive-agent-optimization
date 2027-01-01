# SPDX-License-Identifier: Apache-2.0
"""Compare a trusted local implementation with the published single-observation cases."""

import argparse
import json
import subprocess
import sys
from pathlib import Path


def unique(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("duplicate key")
    return obj


def matches(command, case):
    data = json.dumps(case["packet"], separators=(",", ":")).encode()
    try:
        result = subprocess.run(
            command,
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
        expected = case["expected"]
        code = 1 if expected["decision"] == "reject" else 0
        return (
            result.returncode == code
            and len(result.stdout) <= 4096
            and json.loads(result.stdout.decode("utf-8"), object_pairs_hook=unique)
            == expected
        )
    except (OSError, ValueError, RecursionError, subprocess.TimeoutExpired):
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        nargs=argparse.REMAINDER,
        help="Trusted local program and arguments, e.g. node offerwatch.js",
    )
    args = parser.parse_args()
    if not args.command:
        parser.error("supply the command to test")
    cases = json.loads(
        Path(__file__).with_name("cases.json").read_bytes(), object_pairs_hook=unique
    )
    if not cases or len({c["id"] for c in cases}) != len(cases):
        parser.error("empty suite or repeated ID")
    failures = [c["id"] for c in cases if not matches(args.command, c)]
    print(
        json.dumps(
            {
                "profile": "pao-offer-watch/0.2",
                "release": "0.2.0",
                "passed": len(cases) - len(failures),
                "total": len(cases),
                "failed": failures,
            }
        )
    )
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())

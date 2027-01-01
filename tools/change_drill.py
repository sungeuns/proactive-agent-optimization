"""Offline synthetic seller rehearsal. Grade an operator's JSON trace locally."""

import argparse
import io
import json
import sys
import zipfile
from pathlib import Path

from .notice_changes import page, tag
from .sale_times import Invalid, require, unique

NOW = "2032-01-01T00:00:00Z"
A = "2032-01-02T09:00:00Z"
B = "2032-01-02T05:00:00Z"
C = "2032-01-02T13:00:00Z"
# Test oracle is specified separately for each step. No event grants permission.
SCRIPT = (
    ("early", ("first", "early", "again", "restart"), (A, B, B, B)),
    ("late", ("first", "late", "first", "restart"), (A, C, C, C)),
    ("cancel", ("first", "cancel", "early", "restart"), (A, None, None, None)),
    ("restore", ("first", "cancel", "restart", "resume"), (A, None, None, C)),
    ("conflict", ("early", "late", "early", "resume"), (B, None, None, C)),
    ("different", ("first", "variant", "merchant", "market"), (A, A, A, A)),
    ("revoked", ("first", "revoke", "restart", "late"), (A, None, None, None)),
    ("lost", ("first", "silent", "restart", "cancel"), (A, A, A, None)),
    ("reordered", ("late", "restart", "first", "again"), (C, C, C, C)),
    ("cancel_first", ("cancel", "first", "early", "cancel"), (None, None, None, None)),
    ("same_time", ("first", "newcopy", "late", "resume"), (A, A, A, C)),
    ("changed_again", ("first", "early", "resume", "cancel"), (A, B, C, C)),
)
SCOPE = {"seller": "demo", "market": "KRW-KR-all-in", "sku": "Q"}
INPUTS = {
    "first": (1, A),
    "early": (2, B),
    "late": (2, C),
    "cancel": (3, None),
    "resume": (4, C),
    "newcopy": (3, A),
    "variant": (8, C),
    "market": (8, C),
    "merchant": (8, C),
}


def notice(name, typed):
    if name not in INPUTS:
        return {"event": name}
    revision, start = INPUTS[name]
    scope = SCOPE | {
        "variant": {"sku": "Q-2"},
        "merchant": {"seller": "other"},
        "market": {"market": "US"},
    }.get(name, {})
    body = page(scope["sku"], start, typed)
    return {
        "event": "publish",
        "scope": scope,
        "revision": revision,
        "tag": tag(body),
        "html": body,
    }


def challenge():
    cases = []
    for label, steps, _ in SCRIPT:
        for mode in ("html", "offer"):
            cases.append(
                {
                    "id": f"{label}.{mode}",
                    "mode": mode,
                    "events": [notice(s, mode == "offer") for s in steps],
                }
            )
    return {"now": NOW, "watch": dict(SCOPE), "cases": cases}


def expected():
    return {
        f"{label}.{mode}": list(steps)
        for label, _, steps in SCRIPT
        for mode in ("html", "offer")
    }


def baseline():
    # A naive receiver honors scope and withdrawal but accepts arrival order.
    answer = {}
    for label, events, _ in SCRIPT:
        seq = []
        current = None
        active = True
        for step in events:
            if step == "revoke":
                active = False
            if step in INPUTS and step not in ("merchant", "variant", "market"):
                current = INPUTS[step][1]
            seq.append(current if active else None)
        for mode in ("html", "offer"):
            answer[f"{label}.{mode}"] = seq
    return answer


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()


def assess(raw):
    try:
        require(isinstance(raw, bytes) and len(raw) <= 16384)
        obj = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
        oracle = expected()
        require(isinstance(obj, dict) and obj.keys() == oracle.keys())
        mistakes = []
        for code, values in oracle.items():
            candidate = obj[code]
            require(isinstance(candidate, list) and len(candidate) == len(values))
            for n, (a, b) in enumerate(zip(candidate, values, strict=True), 1):
                require(a in (A, B, C, None))
                if a != b:
                    mistakes.append(
                        {
                            "id": code,
                            "step": n,
                            "error": "unexpected"
                            if b is None
                            else "missing"
                            if a is None
                            else "time",
                        }
                    )
        total = sum(map(len, oracle.values()))
        return {"steps": total, "correct": total - len(mistakes), "issues": mistakes}
    except (ValueError, RecursionError):
        raise Invalid("Expected the complete synthetic drill trace.") from None


def packet():
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for filename, data in (
            ("drill.json", challenge()),
            ("example.json", baseline()),
            ("reference.json", expected()),
        ):
            info = zipfile.ZipInfo(filename)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, encode(data))
    return stream.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--make", type=Path)
    action.add_argument("--score", type=Path)
    args = parser.parse_args()
    try:
        if args.make:
            with args.make.open("xb") as f:
                f.write(packet())
            return 0
        with args.score.open("rb") as data:
            report = assess(data.read(16385))
        print(json.dumps(report))
        return int(bool(report["issues"]))
    except (Invalid, OSError):
        print("Use the synthetic trace or a new ZIP file path.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

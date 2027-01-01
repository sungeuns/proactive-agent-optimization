"""Pilot. Reconcile public price observations against a seller's trusted local archive."""

import hashlib
import json
import re
import sys

from tools import offerwatch_renew_calendar as cal

check = cal.check
LIMIT = cal.LIMIT


def encode(value):
    return json.dumps(value, allow_nan=False, separators=(",", ":")).encode("ascii")


def number(value):
    check(type(value) is int and 0 < value <= cal.MAX)
    return value


def digest(raw):
    check(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    return hashlib.sha256(raw).hexdigest()


def frame(left, right, rows):
    """Canonical archive bytes. One trusted observation, no customer-specific data."""
    check(number(left) <= number(right))
    check(type(rows) is list and len(rows) <= 100)
    cells = {}
    for row in rows:
        check(type(row) is list and len(row) == 4)
        name, regular, unit, flag = row
        check(type(name) is str and re.fullmatch("[A-Za-z0-9_.-]{1,64}", name))
        check(name not in cells and type(flag) is bool)
        check(number(unit) <= number(regular))
        cells[name] = row
    return encode([left, right, [cells[k] for k in sorted(cells)]])


def decode(raw):
    check(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    data = json.loads(raw.decode("ascii"))
    check(type(data) is list and len(data) == 3)
    check(frame(*data) == raw)
    return data


def resolve(manifest, available, archive):
    """Match scheduled slots to exact archive fingerprints. Never guess a missing price."""
    check(type(manifest) is list and len(manifest) == 3)
    start, scope, slots = manifest
    cursor = number(start) - 1
    check(type(scope) is list and 1 <= len(scope) <= 100)
    check(
        all(type(n) is str and re.fullmatch("[A-Za-z0-9_.-]{1,64}", n) for n in scope)
    )
    names = set(scope)
    check(len(names) == len(scope))
    check(type(slots) is list and 2 <= len(slots) and len(slots) * len(scope) <= 5000)
    check(type(available) is list and len(available) == len(slots))
    check(archive is None or callable(archive))
    latest = {}
    gaps = {}
    results = []
    for i, (slot, blob) in enumerate(zip(slots, available, strict=True)):
        check(type(slot) is list and len(slot) == 3)
        left, right, sha = slot
        check(cursor < number(left) <= number(right))
        check(sha is None or type(sha) is str and re.fullmatch("[0-9a-f]{64}", sha))
        cursor = right
        if blob is None:
            rows = []
        else:
            a, b, rows = decode(blob)
            check((a, b) == (left, right))
        check(all(row[0] in names for row in rows))
        clean = {n: [n, r, u, s] for n, r, u, s in rows if s == (u < r)}
        missing = names - clean.keys()
        state = "ok"
        if missing:
            # The current page needs a fresh, complete origin response.
            check(i < len(slots) - 1)
            state = "gap"
            if archive is not None and sha is not None:
                copy = archive(i)
                if copy is not None:
                    check(digest(copy) == sha)
                    a, b, kept = decode(copy)
                    check((a, b) == (left, right))
                    original = {n: [n, r, u, s] for n, r, u, s in kept if s == (u < r)}
                    check(original.keys() == names)
                    check(all(original[n] == row for n, row in clean.items()))
                    clean = original
                    state = "restored"
        if sha is not None and clean.keys() == names:
            # A valid-looking change to an accepted frame must also be detected.
            check(digest(frame(left, right, list(clean.values()))) == sha)
        results.append([i, state, sorted(missing)])
        for n in names - clean.keys():
            gaps[n] = [left, right]
            latest.pop(n, None)
        for n, r, u, s in clean.values():
            if not s:
                latest[n] = [left, right, r]
    rows = []
    for n, r, u, s in sorted(clean.values()):
        rows.append([n, r, u, *(latest.get(n, []) if s else [])])
    return encode(
        [start, [left, right, rows], [[n, *gaps[n]] for n in sorted(gaps)]]
    ), results


def read(raw, *, since, review, strict=True):
    """Return the private decision and a compatible downstream public-price snapshot."""
    check(type(raw) is bytes and len(raw) <= LIMIT and type(strict) is bool)
    obj = json.loads(raw.decode("ascii"))
    check(type(obj) is list and len(obj) == 3 and raw == encode(obj))
    start, prices, gaps = obj
    check(type(gaps) is list and len(gaps) <= 100)
    live = cal.inspect(encode(prices), since, review)
    first, _, rows = prices
    check(number(start) < first)
    names = {row[0] for row in rows}
    by_sku = {}
    prior = ""
    for item in gaps:
        check(type(item) is list and len(item) == 3)
        n, left, right = item
        check(type(n) is str and n in names and n > prior)
        check(start <= number(left) <= number(right) < first)
        by_sku[n] = right
        prior = n
    held = set()
    for row in rows:
        n = row[0]
        end = by_sku.get(n, 0)
        if len(row) == 6:
            check(start <= row[3] and end < row[3])
        if since < start or end > since:
            held.add(n)
            if strict:
                del row[3:]
    private = encode(prices)
    chosen = cal.inspect(private, since, review)["check"]
    check(chosen == [n for n in live["check"] if not strict or n not in held])
    return {"check": chosen, "uncertain": sorted(held)}, private


def main(args):
    try:
        raw = sys.stdin.buffer.read(LIMIT + 1)
        check(len(raw) <= LIMIT)
        if args == ["publish"]:
            request = json.loads(raw.decode("ascii"))
            check(type(request) is list and len(request) == 2)
            manifest, frames = request
            check(type(frames) is list)
            fixed = []
            for row in frames:
                check(row is None or type(row) is list and len(row) == 3)
                fixed.append(None if row is None else frame(*row))
            out, _ = resolve(manifest, fixed, None)
        else:
            check(len(args) == 3 and args[0] in ("strict", "witness"))
            result, _ = read(
                raw,
                since=cal.integer(args[1]),
                review=cal.integer(args[2]),
                strict=args[0] == "strict",
            )
            out = encode(result)
        sys.stdout.buffer.write(out)
    except (ValueError, TypeError, OSError, RecursionError, OverflowError):
        print("hold", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

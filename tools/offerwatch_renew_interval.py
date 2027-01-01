"""Grade a redacted timeline locally. Timestamps are elapsed integer milliseconds."""

import json
import sys
from itertools import pairwise
from pathlib import Path

LIMIT = 1048576
MAX_GAP = 150
MIN_READ = 1000


def require(ok):
    if not ok:
        raise ValueError("invalid timeline")


def stamp(value):
    require(type(value) is int and 0 <= value <= 86400000)
    return value


def grade(data):
    require(type(data) is dict and set(data) == {"until", "states", "pixels"})
    until = stamp(data["until"])
    states = data["states"]
    pixels = data["pixels"]
    require(
        type(states) is list
        and 0 < len(states) <= 512
        and type(pixels) is list
        and 2 <= len(pixels) <= 40000
    )
    prior = -1
    last = None
    for row in states:
        require(type(row) is list and len(row) == 2)
        t, value = row
        require(
            prior < stamp(t) < until
            and value in ("ok", "stock", "wait", "changing", "revoked")
        )
        require(value != last and last != "revoked")
        prior, last = t, value
    require(
        states[0][0] == 0
        and type(pixels[0]) is list
        and len(pixels[0]) == 2
        and pixels[0][1] == "blank"
    )
    possible = any(
        row[1] == "ok"
        and (states[i + 1][0] if i + 1 < len(states) else until) - row[0] >= MIN_READ
        for i, row in enumerate(states)
    )
    pos = 0
    first = None
    worst_gap = 0
    prev = -1
    spans = []
    for row in pixels:
        require(type(row) is list and len(row) == 2)
        t, visual = row
        require(
            prev < stamp(t) < until and visual in ("blank", "match", "wrong", "unknown")
        )
        while pos + 1 < len(states) and t >= states[pos + 1][0]:
            pos += 1
        state = states[pos][1]
        label = state if visual == "match" else visual
        if prev >= 0:
            worst_gap = max(worst_gap, t - prev)
        if (
            not spans
            or label != spans[-1][0]
            or (pos != spans[-1][3] and visual == "match")
            or t - prev > MAX_GAP
        ):
            spans.append([label, t, t, pos])
        else:
            spans[-1][2] = t
        if visual in ("match", "wrong") and first is None:
            first = label
        prev = t
    seen = {z[0] for z in spans}

    def elapsed(k):
        return sum(b - a for v, a, b, _ in spans if v == k)

    best = max((b - a for v, a, b, _ in spans if v == "ok"), default=0)
    closed = pixels[-1][1] == "blank"
    hit = possible and best >= MIN_READ and closed
    dirty = bool(seen & {"stock", "revoked", "wait", "wrong"})
    gaps = sum(1 for a, b in pairwise(pixels) if b[0] - a[0] > MAX_GAP)
    return {
        "opportunity": possible,
        "shown": first is not None,
        "first": first,
        "hit": hit,
        "best_ms": best,
        "stock": "stock" in seen,
        "stock_ms": elapsed("stock"),
        "revoked": "revoked" in seen,
        "revoked_ms": elapsed("revoked"),
        "changing": "changing" in seen,
        "wrong": "wrong" in seen,
        "unknown": "unknown" in seen,
        "closed": closed,
        "gap_ms": worst_gap,
        "gaps": gaps,
        "clean": hit
        and not dirty
        and "unknown" not in seen
        and not gaps
        and "changing" not in seen,
        "runs": [[k, a, b] for k, a, b, _ in spans if k != "blank"],
    }


def unique(pairs):
    require(len(dict(pairs)) == len(pairs))
    return dict(pairs)


def load(raw):
    require(type(raw) is bytes and 0 < len(raw) <= LIMIT and b"\\" not in raw)
    try:
        return grade(json.loads(raw.decode("ascii"), object_pairs_hook=unique))
    except (RecursionError, UnicodeError) as e:
        raise ValueError("invalid encoding") from e


def main():
    try:
        require(len(sys.argv) == 2)
        p = Path(sys.argv[1])
        require(not p.is_symlink() and p.is_file())
        with p.open("rb") as fp:
            result = load(fp.read(LIMIT + 1))
    except (ValueError, OSError):
        raise SystemExit(
            "상태와 화면 표본의 시각, 값, 파일 크기를 확인하세요."
        ) from None
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()

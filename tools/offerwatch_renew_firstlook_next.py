"""Build a local recheck queue. An alarm never authorizes a user notification."""

import json
import sys

MAX = 253402300799999


def tick(value):
    if type(value) is not int or not 0 <= value <= MAX:
        raise ValueError
    return value


def times(values):
    if type(values) is not list or len(values) > 512:
        raise ValueError
    return {tick(v) for v in values}


def queue(doc):
    if not isinstance(doc, dict):
        raise TypeError
    at = tick(doc.get("now_ms"))
    if set(doc) == {"now_ms", "expires_ms", "previews_ms"}:
        expires = times(doc["expires_ms"])
        events = doc["previews_ms"]
        if not isinstance(events, list) or len(events) > 256:
            raise ValueError
        todo = set()
        if expires:
            todo.add(min(expires))
        for item in events:
            if type(item) is not list or len(item) != 2:
                raise ValueError
            a, b = map(tick, item)
            if not at < a < b:
                raise ValueError
            todo.update([a, b])
    elif set(doc) == {"now_ms", "pending_ms", "retry_ms"}:
        todo = {t for t in times(doc["pending_ms"]) if t > at}
        retry = doc["retry_ms"]
        if retry is not None:
            todo.add(tick(retry))
    else:
        raise ValueError
    if len(todo) > 512 or any(t <= at for t in todo):
        raise ValueError
    todo = sorted(todo)
    return {
        "action": "recheck" if todo else "idle",
        "next_ms": todo[0] if todo else None,
        "pending_ms": todo,
    }


def distinct(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


if __name__ == "__main__":
    try:
        raw = sys.stdin.buffer.read(32769)
        if len(sys.argv) != 1 or len(raw) > 32768:
            raise ValueError
        print(
            json.dumps(
                queue(json.loads(raw.decode("utf8"), object_pairs_hook=distinct))
            )
        )
    except (ValueError, TypeError, RecursionError):
        raise SystemExit(
            "Expected a fresh schedule or a failed recheck with pending times"
        )

"""Single-use private timer for a host-bound offer. No transport or alert authority."""

import re

PATHS = ("live", "fixed", "plan", "retry", "both")
HINT = ("plan", "both")
RETRY = ("retry", "both")
HTML = "<p>다시 확인할 시각 {at}밀리초 (Unix) · 할인 미확정</p>"
JSON = '<pre>{"revisit_ms":%s}</pre>'
PATTERNS = {
    "html": re.compile(re.escape(HTML).replace(re.escape("{at}"), "([1-9][0-9]{12})")),
    "json": re.compile(re.escape(JSON).replace("%s", "([1-9][0-9]{12})")),
}


def integer(n):
    return type(n) is int and 10**12 <= n < 10**13


def separate(body, fmt):
    """Extract an optional final line. Remaining offer must pass the original strict reader."""
    if type(body) is not str or len(body) > 32768 or fmt not in PATTERNS:
        raise ValueError("Invalid publication")
    head, _, tail = body.rpartition("\n")
    if m := PATTERNS[fmt].fullmatch(tail):
        if not head or any(
            p.fullmatch(line) for line in head.splitlines() for p in PATTERNS.values()
        ):
            raise ValueError("Ambiguous advice")
        return head, int(m[1])
    return body, None


def choose(path, now, until, fixed, advice):
    """Move a local check only inside its authorized lifetime. All times are UTC ms."""
    if (
        path not in PATHS
        or not all(map(integer, (now, until, fixed)))
        or not now < fixed <= until - 600
    ):
        raise ValueError("Invalid timer")
    if path == "live":
        return None
    if path in HINT and integer(advice) and now < advice <= until - 600:
        return advice
    return fixed


def enroll(db, path, *, now, until, fixed, advice):
    at = choose(path, now, until, fixed, advice)
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE rescue (id INTEGER PRIMARY KEY CHECK(id=1),path TEXT, due INTEGER, deadline INTEGER,last INTEGER,closed INTEGER)"
        )
        db.execute("INSERT INTO rescue VALUES(1,?,?,?,?,0)", (path, at, until, now))
    return at


def claim(db, path, *, now, direct, replay, permitted):
    """Call once per local dispatch with merged signals. Reserve the wake before I/O."""
    if (
        not integer(now)
        or path not in PATHS
        or any(type(b) is not bool for b in (direct, replay, permitted))
    ):
        raise ValueError("Invalid dispatch")
    with db:
        db.execute("BEGIN IMMEDIATE")
        owner, due, until, last, closed = db.execute(
            "SELECT path,due,deadline,last,closed FROM rescue WHERE id=1"
        ).fetchone()
        if owner != path:
            raise ValueError("Changed policy")
        if not permitted or now + 600 > until:
            db.execute("UPDATE rescue SET closed=1, due=NULL WHERE id=1")
            return False
        if closed or now <= last:
            return False
        timer = due is not None and now >= due
        db.execute(
            "UPDATE rescue SET last=?,due=? WHERE id=1", (now, None if timer else due)
        )
        return timer or direct or (path in RETRY and replay)


def stop(db):
    with db:
        db.execute("UPDATE rescue SET closed=1, due=NULL WHERE id=1")

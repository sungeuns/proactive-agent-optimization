"""Private, local Source handoff. No merchant request, clock override or UI."""

import hmac
from contextlib import closing
from pathlib import Path

from tools import offerwatch_catch_wake as wake

device, source, need = wake.device, wake.source, wake.need
PROFILE = "KR-single-no-extras-v1"
FIELDS = {"profile", "series", "saved", "sale", "sha256", "consent"}
ERRORS = (OSError, ValueError, TypeError, RecursionError, OverflowError)


def _token(record, digest):
    # The existing Finish request stays in its SQLite transaction. The host
    # gets a local correlation value bound to every byte, not just the last row.
    scope = wake.encode(
        [
            "OfferWatch-Source-1",
            PROFILE,
            record["watch"]["series"],
            record["saved"],
            record["sale"],
            digest,
        ]
    )
    key = bytes.fromhex(record["request"])
    return hmac.digest(key, scope, "sha256")[:16].hex()


def _same(path, raw):
    try:
        return source.load(path) == raw
    except ERRORS:
        return False


def _decide(old, op, series, path, info):
    if "closed" in old:
        return (*device.close(old["closed"]), None)
    if op == "confirm":
        need("active" in old)
        active = old["active"]
        need(active["claimed"] is not None)
        need(active["reader"]["inner"]["user"]["series"] == series)
    else:
        need("request" in old)
        need(old["watch"]["series"] == series)
        # A response for a different request must not retire this checkout.
        need(hmac.compare_digest(info["request"], _token(old, info["sha256"])))
    try:
        raw = source.load(path)
        meta = source.metadata(raw, series)
    except ERRORS:
        return (*device.close("changed"), None)
    if meta["end"] != info["saved"] // 1000 or meta["sha256"] != info["sha256"]:
        return (*device.close("changed"), None)
    now = wake.millis()
    if op == "confirm":
        event = ["verify", now, info["saved"], info["sale"], True, raw.decode("ascii")]
    else:
        event = [
            "finish",
            now,
            {
                "request": old["request"],
                "series": series,
                "saved": info["saved"],
                "sale": info["sale"],
                "consent": True,
                "cart": info["cart"],
            },
        ]
    state, result = device.step(old, event)
    if result["status"] not in ("checkout", "local_card"):
        return state, result, None
    if not _same(path, raw):
        return (*device.close("changed"), None)
    checked = wake.millis()
    need(checked >= now)
    if checked >= result["start_before_ms"]:
        return (*device.close("late"), None)
    if op == "confirm":
        # Whole-journal validation can take time. Move Finish's earliest
        # acceptable cart start to the end of the check, never backwards.
        state = state | {"checked": checked, "clock": checked}
        result.update(
            profile=PROFILE,
            sha256=meta["sha256"],
            checked_ms=checked,
            request=_token(state, meta["sha256"]),
        )
    return state, result, raw


def handle(op, db, series, public, info):
    """Preserve Finish's state format and one-use transaction for both steps."""
    need(op in ("confirm", "quote") and type(info) is dict)
    wake.name(series, wake.SERIES)
    db, path = Path(db).absolute(), Path(public).absolute()
    need(db != path)
    fields = FIELDS if op == "confirm" else FIELDS | {"request", "cart"}
    if info.get("consent") is False and set(info) in ({"consent"}, fields):
        return device.handle(db, ["withdraw"])
    need(set(info) == fields and info["consent"] is True)
    need(info["series"] == series and info["profile"] == PROFILE)
    device.ms(info["saved"])
    device.ms(info["sale"])
    wake.name(info["sha256"], r"[0-9a-f]{64}")
    if op == "quote":
        wake.name(info["request"], r"[0-9a-f]{32}")
    wake.ring.follow.inbox.private(db)
    with closing(device.connect(db)) as conn, conn:
        conn.execute("PRAGMA busy_timeout=200")
        device.begin(conn)
        rows = conn.execute(
            "SELECT version,CASE WHEN length(state)<=? THEN state END FROM device LIMIT 2",
            (device.LIMIT,),
        ).fetchall()
        need(len(rows) == 1 and rows[0][0] == device.VERSION)
        blob = rows[0][1]
        need(type(blob) is bytes)
        old = wake.decode(blob)
        need(device.pack(old) == blob)
        state, result, raw = _decide(old, op, series, path, info)
        body = device.pack(state)
        if body != blob:
            need(
                conn.execute(
                    "UPDATE device SET state=? WHERE version=?", (body, device.VERSION)
                ).rowcount
                == 1
            )
    if raw is not None:
        # Suppress a late/stale handoff even if the DB commit itself was slow.
        same = _same(path, raw)
        after = wake.millis()
        start = result["checked_ms"] if op == "confirm" else result["issued_ms"]
        if not same or not start <= after < result["start_before_ms"]:
            if op == "confirm":
                device.handle(db, ["withdraw"])
            return wake.view("changed" if not same else "late")
        if op == "confirm":
            # A competing withdrawal may have committed during the final read.
            status = device.handle(db, ["status", after])
            if status["status"] != "pending":
                return status
            if not after <= wake.millis() < result["start_before_ms"]:
                device.handle(db, ["withdraw"])
                return wake.view("late")
    return result


def command(args):
    op, db, series, path = args
    return handle(op, db, series, path, wake.decode(device.read(4096)))

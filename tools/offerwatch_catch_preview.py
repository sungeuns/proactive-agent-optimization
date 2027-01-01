"""Offline experiment. Reopen one pending review, consume at the last local check."""

import re
from contextlib import closing
from pathlib import Path

from optional import lantern_latch_pulse_gap_window_overlap_shop_gate as gate
from tools import offerwatch_catch_inbox as inbox
from tools.offerwatch_catch_inbox import client, need


def _table(series, times, rows):
    header = "".join(f"<th>{at}</th>" for at in times)
    out = [
        '<!doctype html><html lang="ko"><meta charset="utf-8"><title>배송 포함 가격 이력</title>',
        f"<h1>{series}</h1><p>관측 초별 배송 포함 원</p>",
        f"<table><tr><th>상품</th>{header}</tr>",
    ]
    for sku, prices in rows:
        missing = "<td></td>" * (len(times) - len(prices))
        cells = "".join(f"<td>{v:,}</td>" for v in prices)
        out.append(f"<tr><th>{sku}</th>{missing}{cells}</tr>")
    out.append("</table></html>")
    raw = "\n".join(out).encode()
    need(len(raw) <= client.LIMIT)
    return raw


def publish_table(series, tables):
    """Make exactly the public Run fields readable as a time-ordered price table."""
    _, _, times, rows = client.decode(client.publish("run", series, tables))
    return _table(series, times, rows)


def read_table(series, raw, at):
    """Only the canonical bounded table, not arbitrary merchant markup."""
    client.name(series, client.SERIES)
    client.positive(at)
    need(type(raw) is bytes and 0 < len(raw) <= client.LIMIT)
    lines = raw.decode().split("\n")
    need(4 <= len(lines) <= 2004)
    times = [int(s) for s in re.findall(r"<th>([0-9]{1,10})</th>", lines[2])]
    need(1 <= len(times) <= 8)
    rows = []
    for line in lines[3:-1]:
        match = re.match(r"<tr><th>([A-Za-z0-9_.-]{1,50})</th>", line)
        need(match)
        values = [
            int(s.replace(",", ""))
            for s in re.findall(r"<td>([0-9,]{1,15})</td>", line)
        ]
        need(1 <= len(values) <= len(times))
        rows.append([match[1], values])
    body = client.render("run", series, times, rows)
    client.parse("run", series, body, at)
    need(_table(series, times, rows) == raw)
    return body


def _locked(path, action):
    path = Path(path).absolute()
    inbox.private(path)
    with closing(client.connect(path)) as db, db:
        client.begin(db)
        rows = db.execute(
            "SELECT version, CASE WHEN length(state)<=? THEN state END FROM inbox LIMIT 2",
            (inbox.MAX_STATE,),
        ).fetchall()
        need(len(rows) == 1 and rows[0][0] == inbox.VERSION)
        blob = rows[0][1]
        need(type(blob) is bytes and 0 < len(blob) <= inbox.MAX_STATE)
        state = client.decode(blob)
        need(inbox.pack(state) == blob)
        after, result = action(state)
        if after != state:
            changed = db.execute(
                "UPDATE inbox SET state=? WHERE version=?",
                (inbox.pack(after), inbox.VERSION),
            )
            need(changed.rowcount == 1)
    return result


def peek(path, now, at):
    """Like take but keep a valid ticket. This never authorizes display."""
    client.positive(at)
    client.positive(now)
    need(at <= now)

    def read(state):
        updated, ticket = inbox.advance(state, "take", now, at, None)
        if ticket["status"] == "review":
            updated = updated | {"pending": ticket}
        return updated, ticket

    return _locked(path, read)


def claim(
    path, ticket, quote, *, series, sku, cap, observed, sale, firm, clock, consent
):
    """Local host only. Sample the clock under lock. No external side effect.

    The host serializes consent and submission and rechecks time after commit.
    A ready result is consumed even if its caller dies before submission.
    """
    client.name(series, client.SERIES)
    client.name(sku, client.IDENT)
    client.amount(cap)
    client.positive(observed)
    client.positive(firm, 9_999_999_999_999)
    client.positive(sale, 9_999_999_999_999)
    need(type(consent) is bool)

    def check(state):
        if "closed" in state:
            return state, state["closed"]
        user = state["user"]
        if (series, sku, cap) != (user["series"], user["sku"], user["cap"]):
            return state, "changed"
        if not consent:
            return {"closed": "withdrawn"}, "withdrawn"
        ms = clock()
        client.positive(ms, 9_999_999_999_999)
        now = ms // 1000
        need(now >= state["clock"])
        if now >= user["stop"]:
            return {"closed": "expired"}, "expired"
        if observed != state["times"][-1]:
            return state, "changed"
        taken, pending = inbox.advance(state, "take", now, observed, None)
        if pending["status"] != "review":
            return taken, pending["status"]
        keep = state | {"clock": now}
        if type(ticket) is not dict or client.encode(ticket) != client.encode(pending):
            return keep, "changed"
        status = gate.check(
            pending,
            quote,
            sku=sku,
            cap=cap,
            observed=observed,
            sale=sale,
            firm=min(firm, user["stop"] * 1000),
            now=ms,
            consent=consent,
        )
        return taken if status == "ready" else keep, status

    return _locked(path, check)

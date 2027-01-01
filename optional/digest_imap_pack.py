"""A fixed numeric catalog in 12-item MIME lines for the loopback IMAP study."""

import argparse
import base64
import json
import smtplib
from collections import Counter

from pao.core import require

from . import digest_imap as d

REPORT = d.REPORT.with_name("digest-imap-pack.json")
MIME = b"Content-Type: application/octet-stream\r\nContent-Transfer-Encoding: base64\r\n\r\n"
ROWS = 12
WIDTH = 64


def header(n, v):
    require(n in d.SIZES and 1 <= v <= 11)
    return f"KR|{n:05}|{v:03}|Shipped KRW|{d.END}".encode().ljust(48)


def cell(i, p):
    require(0 <= i < 4096 and 100000 <= p <= 999999)
    return (i << 20 | p).to_bytes(4, "big")


def make(n, v):
    raw = header(n, v) + b"".join(
        cell(i, p) for i, p in enumerate(d.catalog(n, v).values())
    )
    text = b"\r\n".join(
        base64.b64encode(raw[i : i + 48]) for i in range(0, len(raw), 48)
    )
    mail = (
        f"From: {d.FROM}\r\nTo: {d.TO}\r\nSubject: KR digest\r\nMIME-Version: 1.0\r\n".encode()
        + MIME
        + text
        + b"\r\n"
    )
    return text, mail


def lines(n, want, allow):
    require(type(allow) is bool and all(type(i) is int and 0 <= i < n for i in want))
    if not allow or not want:
        return []
    groups = sorted({i // ROWS for i in want})
    require(len(groups) <= d.FETCH_LIMIT)
    spans = [(0, WIDTH)]
    for g in groups:
        size = min(ROWS, n - g * ROWS) * 4
        start = (g + 1) * (WIDTH + 2)
        length = (size + 2) // 3 * 4
        prev, count = spans[-1]
        if prev + count + 2 == start:
            spans[-1] = (prev, count + 2 + length)
        else:
            spans.append((start, length))
    return spans


def parse(n, v, mime, spans, chunks):
    require(mime == MIME and len(chunks) == (len(spans) or 1))
    found = {}
    complete = not spans
    if complete:
        spans = [(0, len(chunks[0]))]
    for (start, count), chunk in zip(spans, chunks, strict=True):
        require(len(chunk) == count and start % (WIDTH + 2) == 0)
        for j, row in enumerate(chunk.split(b"\r\n")):
            index = start // (WIDTH + 2) + j
            raw = base64.b64decode(row, validate=True)
            require(base64.b64encode(raw) == row)
            if index == 0:
                require(raw == header(n, v))
                continue
            first = (index - 1) * ROWS
            require(len(raw) == min(ROWS, n - first) * 4)
            for off in range(0, len(raw), 4):
                word = int.from_bytes(raw[off : off + 4], "big")
                key = word >> 20
                price = word & 0xFFFFF
                require(
                    key not in found
                    and key == first + off // 4
                    and 100000 <= price <= 999999
                )
                found[key] = price
    require(spans[0][0] == 0 and (not complete or len(found) == n))
    return found


def trial(conn, uid, n, v, material, save=None):
    text, mail = material
    prices = list(d.catalog(n, v).values())
    result = {"smtp": len(mail)}
    for arm in ("all", *d.SHAPES) if v > 1 else ("all",):
        want = list(range(n)) if arm == "all" else d.positions(n, arm)
        spans = lines(n, want, arm != "all")
        chunks = [text[s : s + length] for s, length in spans] if spans else [text]
        if conn is not None:
            mime, parts, meta = d.measure(conn, uid, spans)
            require(mime == MIME and parts == chunks)
        else:
            meta = save[arm]
            require(len(meta) == 4 and all(type(x) is int and x > 0 for x in meta))
            require(
                4 <= meta[2] <= 10
                and meta[:2] == d.expected(uid, meta[2], MIME, chunks, spans)
            )
        got = parse(n, v, MIME, spans, chunks)
        require(all(got.get(i) == prices[i] for i in want))
        result[arm] = meta
    if save is not None:
        require(save == result)
    return result


def plan():
    return [(n, v) for n in d.SIZES for v in range(1, 12)]


def run():
    with d.lab() as box:
        with smtplib.SMTP(
            d.HOST, box.smtp, local_hostname="localhost", timeout=10
        ) as smtp:
            for n, v in plan():
                require(not smtp.sendmail(d.FROM, d.TO, make(n, v)[1]))
        with box.connect(0) as conn:
            total, epoch = d.select_inbox(conn)
            require(epoch > 0 and total == len(plan()))
            rows = [
                trial(conn, i, n, v, make(n, v)) for i, (n, v) in enumerate(plan(), 1)
            ]
            require(conn.uid("SEARCH", None, "SEEN") == ("OK", [b""]))
        with box.connect(1) as other:
            require(d.select_inbox(other)[0] == 0)
    return {"pin": d.PIN, "seen": 0, "other": 0, "rows": rows}


def verify(data):
    require(
        data.keys() == {"pin", "seen", "other", "rows"}
        and data["pin"] == d.PIN
        and data["other"] == data["seen"] == 0
    )
    totals = {n: Counter() for n in d.SIZES}
    for i, ((n, v), row) in enumerate(zip(plan(), data["rows"], strict=True), 1):
        trial(None, i, n, v, make(n, v), row)
        t = totals[n]
        if v == 1:
            t["initial_smtp"] = row["smtp"]
            t["initial_fetch"] = sum(row["all"][:2])
        else:
            t["smtp"] += row["smtp"]
            for k in ("all", *d.SHAPES):
                t[k] += sum(row[k][:2])
    return totals


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    if args.measure:
        require(not REPORT.exists())
    result = run() if args.measure else json.loads(REPORT.read_bytes())
    summary = verify(result)
    if args.measure:
        with REPORT.open("xb") as f:
            f.write(d.canonical(result))
    require(REPORT.read_bytes() == d.canonical(result))
    print(json.dumps(summary))

"""Read synthetic offer rows from local GreenMail, replay exact protocol sizes offline."""

import argparse
import base64
import gzip
import json
import random
import re
import smtplib
from collections import Counter
from dataclasses import dataclass
from statistics import median
from time import monotonic_ns

from pao.core import require

from .inbox_lab import HOST, PIN, ROOT, lab
from .inbox_lab_trial import select_inbox

REPORT = ROOT / "results/digest-imap.json"
SIZES = (48, 192, 1024, 4096)
SHAPES = ("late", "near", "four", "sixteen")
FAULTS = ("reorder", "transfer", "damaged", "old", "conflict")
FROM = "shop@example.invalid"
TO = "buyer0@example.invalid"
END = "2031-02-12T00:00:00Z"
FIELDS = "HEADER.FIELDS (CONTENT-TYPE CONTENT-TRANSFER-ENCODING)"
HEADER = "BODY.PEEK[" + FIELDS + "]"
ROW = 15
PREFIX = 2048
FETCH_LIMIT = 32
LINE = re.compile(rb"(S[0-9]{5}) ([1-9][0-9]{5})")


def positions(n, shape):
    require(n in SIZES and shape in SHAPES)
    if shape == "late":
        return [n - 2]
    if shape == "near":
        return list(range(n - 5, n - 1))
    count = 4 if shape == "four" else 16
    return [(2 * i + 1) * n // (2 * count) for i in range(count)]


def sku(i):
    return f"S{i:05}".encode()


def head(n, v):
    return f"KR | {n:05} | Rev {v:03} | Shipped KRW | Until {END}\r\n".encode()


def sentence_tail(v):
    return f" | KR | Rev {v:03} | Until {END}".encode()


def catalog(n, v):
    rng = random.Random(n * 1000 + v)
    return {sku(i): rng.randrange(100000, 500000) for i in range(n)}


def transfer(raw):
    return base64.encodebytes(raw).strip().replace(b"\n", b"\r\n")


def mime(zipped, encoded):
    content = b"application/gzip" if zipped else b'text/plain; charset="us-ascii"'
    cte = b"base64" if encoded else b"7bit"
    return (
        b"Content-Type: "
        + content
        + b"\r\nContent-Transfer-Encoding: "
        + cte
        + b"\r\n\r\n"
    )


@dataclass(frozen=True)
class Mail:
    n: int
    version: int
    kind: str = "table"
    fault: str = ""

    def build(self):
        n, v = self.n, self.version
        require(n in SIZES and 1 <= v <= 11 and self.kind in ("table", "plain", "gzip"))
        require(not self.fault or (self.kind == "table" and self.fault in FAULTS))
        if self.fault == "old":
            v -= 1
        items = list(catalog(n, v).items())
        if self.kind == "plain":
            text = (
                b"\r\n".join(
                    b"SKU "
                    + s
                    + b" | Shipped KRW "
                    + str(p).encode()
                    + sentence_tail(v)
                    for s, p in items
                )
                + b"\r\nEnd"
            )
        else:
            rows = [s + b" " + str(p).encode() + b"\r\n" for s, p in items]
            where = n - 2
            if self.fault == "reorder":
                rows[0], rows[where] = rows[where], rows[0]
            if self.fault == "damaged":
                rows[where] = sku(where) + b" --oops\r\n"
            if self.fault == "conflict":
                rows[0] = sku(where) + b" 999999\r\n"
            text = head(n, v) + b"".join(rows) + b"End"
        zipped = self.kind == "gzip"
        encoded = zipped or self.fault == "transfer"
        if zipped:
            text = gzip.compress(text, compresslevel=9, mtime=0)
        if encoded:
            text = transfer(text)
        headers = mime(zipped, encoded)
        raw = (
            f"From: {FROM}\r\nTo: {TO}\r\nSubject: KR digest\r\nMIME-Version: 1.0\r\n".encode()
            + headers
            + text
            + b"\r\n"
        )
        return headers, text, raw


def intervals(n, want, width):
    require(width in (1, 16) and 1 <= len(want) <= FETCH_LIMIT)
    require(all(type(i) is int and 0 <= i < n for i in want))
    starts = sorted({i // width * width for i in want})
    groups = []
    for first in starts:
        stop = min(first + width, n)
        if groups and groups[-1][1] == first:
            groups[-1] = (groups[-1][0], stop)
        else:
            groups.append((first, stop))
    origin = len(head(n, 1))
    return [(0, origin)] + [
        (origin + ROW * start, ROW * (stop - start)) for start, stop in groups
    ]


def slices(n, want, mode):
    if mode == "full":
        return []
    if mode == "prefix":
        return [(0, PREFIX)]
    require(mode in ("row", "block"))
    return intervals(n, want, 1 if mode == "row" else 16)


def parse_table(body, mail):
    h = head(mail.n, mail.version)
    require(body.startswith(h) and body.endswith(b"End"))
    inner = body[len(h) : -3]
    require(len(inner) == mail.n * ROW)
    prices = {}
    for i in range(0, len(inner), ROW):
        line = inner[i : i + ROW]
        require(line[-2:] == b"\r\n" and LINE.fullmatch(line[:-2]))
        key = line[:6]
        require(key not in prices)
        prices[key] = int(line[7:-2])
    require(prices.keys() == {sku(i) for i in range(mail.n)})
    return prices


def full(mail, headers, data):
    if headers == mime(True, True):
        require(mail.kind == "gzip")
        data = gzip.decompress(
            base64.b64decode(data.replace(b"\r\n", b""), validate=True)
        )
    elif headers == mime(False, True):
        data = base64.b64decode(data.replace(b"\r\n", b""), validate=True)
    else:
        require(headers == mime(False, False))
    if mail.kind == "plain":
        lines = data.split(b"\r\n")
        require(lines.pop() == b"End")
        suffix = sentence_tail(mail.version)
        require(
            all(line.endswith(suffix) and line.startswith(b"SKU ") for line in lines)
        )
        compact = [
            line[4 : -len(suffix)].replace(b" | Shipped KRW ", b" ") for line in lines
        ]
        data = head(mail.n, mail.version) + b"\r\n".join(compact) + b"\r\nEnd"
    return parse_table(data, mail)


def partial(mail, headers, parts, spans):
    require(headers == mime(False, False) and parts and spans)
    h = head(mail.n, mail.version)
    require(parts[0].startswith(h) and len(parts) == len(spans))
    if spans == [(0, PREFIX)]:
        require(len(parts[0]) <= PREFIX)
        inner = parts[0][len(h) :]
        lines = [(0, inner[: len(inner) // ROW * ROW])]
    else:
        lines = [
            ((start - len(h)) // ROW, data)
            for (start, length), data in zip(spans[1:], parts[1:], strict=True)
            if len(data) == length
        ]
        require(len(lines) == len(parts) - 1 and parts[0] == h)
    seen = {}
    for first, chunk in lines:
        for j in range(0, len(chunk), ROW):
            line = chunk[j : j + ROW]
            key = sku(first + j // ROW)
            require(
                line[-2:] == b"\r\n" and LINE.fullmatch(line[:-2]) and key == line[:6]
            )
            seen[key] = int(line[7:-2])
    return seen


def extract(mail, headers, parts, spans):
    try:
        return (
            partial(mail, headers, parts, spans)
            if spans
            else full(mail, headers, parts[0])
        )
    except (ValueError, OSError, EOFError, IndexError):
        return None


def request(spans):
    items = (
        " ".join(f"BODY.PEEK[TEXT]<{s}.{length}>" for s, length in spans)
        or "BODY.PEEK[TEXT]"
    )
    return f"(UID {HEADER} {items})"


def expected(uid, tag_size, headers, parts, spans):
    # GreenMail, one stable inbox: fixture sequence number == UID.
    command = f" UID FETCH {uid} {request(spans)}\r\n".encode()
    first = f"* {uid} FETCH (UID {uid} BODY[{FIELDS}] {{{len(headers)}}}\r\n".encode()
    rx = len(first) + len(headers)
    for i, data in enumerate(parts):
        offset = f"<{spans[i][0]}>" if spans else ""
        rx += len(f" BODY[TEXT]{offset} {{{len(data)}}}\r\n") + len(data)
    return [
        tag_size + len(command),
        rx + len(b")\r\n OK FETCH completed.\r\n") + tag_size,
    ]


def measure(conn, uid, spans):
    tx = []
    rx = []
    send, read, line = conn.send, conn.read, conn.readline

    def sent(raw):
        tx.append(raw)
        return send(raw)

    def got(raw):
        rx.append(raw)
        return raw

    conn.send = sent
    conn.read = lambda n: got(read(n))
    conn.readline = lambda: got(line())
    try:
        started = monotonic_ns()
        status, reply = conn.uid("FETCH", str(uid), request(spans))
        elapsed = (monotonic_ns() - started) // 1000
        require(status == "OK" and len(tx) == 1 and reply[-1] == b")")
        first, headers = reply[0]
        require(first.startswith(f"{uid} (UID {uid} BODY[{FIELDS}] ".encode()))
        parts = []
        for i, (desc, raw) in enumerate(reply[1:-1]):
            origin = f"<{spans[i][0]}>" if spans else ""
            require(desc == f" BODY[TEXT]{origin} {{{len(raw)}}}".encode())
            parts.append(raw)
        require(len(parts) == (len(spans) or 1))
        tag_size = len(tx[0].split()[0])
        stats = [len(tx[0]), sum(map(len, rx)), tag_size, elapsed]
        require(stats[:2] == expected(uid, tag_size, headers, parts, spans))
        return headers, parts, stats
    finally:
        conn.send, conn.read, conn.readline = send, read, line


def one(conn, uid, mail, material, want, mode, saved=None):
    headers, body, _ = material
    steps = []
    spans = slices(mail.n, want, mode)
    while True:
        parts = [body[s : s + length] for s, length in spans] if spans else [body]
        if conn is not None:
            actual, real, step = measure(conn, uid, spans)
            require(headers == actual and parts == real)
        else:
            step = saved["calls"][len(steps)]
            require(all(type(x) is int and x > 0 for x in step) and len(step) == 4)
            require(4 <= step[2] <= 10)
            require(step[:2] == expected(uid, step[2], headers, parts, spans))
        steps.append(step)
        prices = extract(mail, headers, parts, spans)
        if prices is not None or not spans or mode == "prefix":
            break
        spans = []
    values = [prices.get(sku(i)) if prices is not None else None for i in want]
    row = {"calls": steps, "values": values}
    if saved is not None:
        require(saved == row)
    return row


def plan():
    for n in SIZES:
        yield Mail(n, 1)
        for v in range(2, 12):
            for kind in ("plain", "table", "gzip"):
                yield Mail(n, v, kind)
    for fault in FAULTS:
        yield Mail(192, 2, fault=fault)


def commands(mail):
    yield "all", [], "full"
    if mail.kind != "table" or mail.version == 1:
        return
    for shape in ("late",) if mail.fault else SHAPES:
        want = positions(mail.n, shape)
        for mode in ("row", "block", "prefix"):
            yield shape + "-" + mode, want, mode


def mailbox():
    with lab() as box:
        with smtplib.SMTP(
            HOST, box.smtp, local_hostname="localhost", timeout=10
        ) as smtp:
            for mail in plan():
                require(not smtp.sendmail(FROM, TO, mail.build()[2]))
        with box.connect(0) as conn:
            total, epoch = select_inbox(conn)
            require(epoch > 0 and total == len(list(plan())))
            require(
                conn.uid("SEARCH", None, "ALL")
                == ("OK", [b" ".join(str(i).encode() for i in range(1, total + 1))])
            )
            rows = []
            for uid, mail in enumerate(plan(), 1):
                material = mail.build()
                records = {}
                for key, want, mode in commands(mail):
                    if key == "all":
                        want = (
                            positions(mail.n, "late")
                            if mail.fault
                            else list(range(mail.n))
                        )
                    record = one(conn, uid, mail, material, want, mode)
                    if key == "all" and not mail.fault:
                        require(
                            record["values"]
                            == list(catalog(mail.n, mail.version).values())
                        )
                        record["values"] = "full"
                    records[key] = record
                rows.append(records)
                if uid % 20 == 0:
                    print("checked", uid, flush=True)
            require(conn.uid("SEARCH", None, "SEEN") == ("OK", [b""]))
        with box.connect(1) as other:
            require(select_inbox(other)[0] == 0)
    return {"pin": PIN, "rows": rows, "seen": 0, "other": 0}


def byte_cost(record):
    return sum(tx + rx for tx, rx, _, _ in record["calls"])


def verify(result):
    require(result.keys() == {"rows", "pin", "seen", "other"})
    require(result["pin"] == PIN and result["seen"] == result["other"] == 0)
    stats = {n: {} for n in SIZES}
    totals = Counter()
    faults = {}
    for uid, (mail, saved) in enumerate(zip(plan(), result["rows"], strict=True), 1):
        material = mail.build()
        prices = catalog(mail.n, mail.version)
        require(set(saved) == {k for k, _, _ in commands(mail)})
        totals.update(messages=1, mail_bytes=len(material[2]))
        for key, want, mode in commands(mail):
            record = saved[key]
            trial = record
            if key == "all":
                want = positions(mail.n, "late") if mail.fault else list(range(mail.n))
                if not mail.fault:
                    require(record["values"] == "full")
                    trial = record | {"values": list(prices.values())}
            one(None, uid, mail, material, want, mode, trial)
            cost = byte_cost(record)
            elapsed = sum(v[3] for v in record["calls"])
            count = len(record["calls"])
            totals.update(fetch=count, bytes=cost)
            if mail.fault:
                faults.setdefault(mail.fault, {})[key] = [
                    count,
                    cost,
                    trial["values"][0],
                ]
                continue
            values = trial["values"]
            require(
                all(
                    value is None or value == prices[sku(i)]
                    for i, value in zip(want, values, strict=True)
                )
            )
            require(mode == "prefix" or None not in values)
            name = "setup" if mail.version == 1 else mail.kind if key == "all" else key
            samples = stats[mail.n].setdefault(name, Counter())
            samples.update(
                bytes=cost,
                calls=count,
                seen=len(values) - values.count(None),
                wanted=len(want),
            )
            samples.setdefault("us", []).append(elapsed)
    for group in stats.values():
        for sample in group.values():
            sample["median_us"] = median(sample.pop("us"))
    return {"totals": dict(totals), "by_size": stats, "exceptions": faults}


def canonical(data):
    return (json.dumps(data, separators=(",", ":"), sort_keys=True) + "\n").encode()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    if args.measure:
        require(not REPORT.exists())
    output = mailbox() if args.measure else json.loads(REPORT.read_bytes())
    summary = verify(output)
    if args.measure:
        with REPORT.open("xb") as stream:
            stream.write(canonical(output))
    require(REPORT.read_bytes() == canonical(output))
    print(json.dumps(summary))

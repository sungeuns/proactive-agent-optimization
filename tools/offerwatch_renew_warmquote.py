"""Plain HTML and JSON for the same bounded quote. No network or general-purpose page ingestion."""

import hashlib
import re
import sys
from contextlib import closing

from . import offerwatch_renew_quotepulse as qp
from .offerwatch_renew_dailywatch import decode, number, require
from .offerwatch_renew_offercheck import encode

CODE = r"([A-Za-z0-9][A-Za-z0-9._-]{0,63})"
POS = r"([1-9][0-9]{0,15})"
HEAD = "<table><tr><th>SKU</th><th>Count</th><th>Unit</th><th>Amount</th></tr>"
LINE = f"<tr><td>{CODE}</td><td>{POS}</td><td>{POS}</td><td>{POS}</td></tr>"
CARD = re.compile(
    rf"<article><h1>{CODE}</h1><p>{CODE} / {re.escape(qp.TERMS)}</p>"
    rf"<p>(20[0-9]{{2}}-[0-9]{{2}}-[0-9]{{2}}) / revision {POS}</p>"
    rf"<p>From {POS} until {POS}</p>{HEAD}{LINE}{LINE}</table><p>Total {POS} KRW</p></article>"
)


def markup(frame):
    qp.inspect(frame)
    quote = frame["quote"]
    require([line[0] for line in quote["lines"]] == quote["skus"])
    parts = [
        f"<article><h1>{quote['shop']}</h1><p>{frame['series']} / {qp.TERMS}</p>",
        f"<p>{quote['day']} / revision {frame['rev']}</p>",
        f"<p>From {frame['at']} until {frame['until']}</p>",
        HEAD,
    ]
    for unit, (sku, n, total) in zip(quote["price_minor"], quote["lines"], strict=True):
        parts.append(
            f"<tr><td>{sku}</td><td>{n}</td><td>{unit}</td><td>{total}</td></tr>"
        )
    parts.append(f"</table><p>Total {quote['basket_minor']} KRW</p></article>")
    return "".join(parts).encode("ascii")


def extract(body, kind):
    require(type(body) is bytes and 0 < len(body) <= 65536)
    if kind == "json":
        frame = decode(body)
        qp.inspect(frame)
        return frame
    require(kind == "html")
    m = CARD.fullmatch(body.decode("ascii"))
    require(m is not None)
    shop, series, day, rev, at, until, a, n, x, left, b, k, y, right, total = m.groups()
    frame = {
        "series": series,
        "terms": qp.TERMS,
        "rev": int(rev),
        "at": int(at),
        "until": int(until),
        "quote": {
            "shop": shop,
            "day": day,
            "skus": [a, b],
            "price_minor": [int(x), int(y)],
            "lines": [[a, int(n), int(left)], [b, int(k), int(right)]],
            "basket_minor": int(total),
        },
    }
    require(markup(frame) == body)
    return frame


HEADER = "period,requests,groups,private"
LIMIT = 1_048_576
CART_US = 18980


def decimal(value, high):
    require(type(value) is str and re.fullmatch(r"0|[1-9][0-9]{0,6}", value))
    return number(int(value), 0, high)


def parse(raw):
    require(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    lines = raw.decode("utf-8-sig").replace("\r\n", "\n").removesuffix("\n").split("\n")
    require(2 <= len(lines) <= 4097 and lines[0] == HEADER)
    rows = []
    prev = 0
    for line in lines[1:]:
        k, n, g, p = (decimal(x, 1000000) for x in line.split(","))
        require(k > prev and n >= 1 and p <= n and (0 if p == n else 1) <= g <= n - p)
        rows.append((k, n, g, p))
        prev = k
    return rows


def groups(raw):
    """Reduce anonymous local buckets, splitting on every price revision."""
    require(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    lines = raw.decode("utf-8-sig").replace("\r\n", "\n").removesuffix("\n").split("\n")
    require(2 <= len(lines) <= 50001 and lines[0] == "period,public_group,count")
    rows = []
    seen = set()
    for line in lines[1:]:
        period, group, count = (decimal(s, 1_000_000) for s in line.split(","))
        require(period > 0 and count > 0)
        if not rows or rows[-1][0] != period:
            require(len(rows) < 4096 and (not rows or period > rows[-1][0]))
            rows.append([period, 0, 0, 0])
            seen.clear()
        r = rows[-1]
        r[1] += count
        require(r[1] <= 1_000_000)
        if group == 0:
            r[3] += count
        elif group not in seen:
            seen.add(group)
            r[2] += 1
    data = (HEADER + "\n" + "\n".join(",".join(map(str, row)) for row in rows)).encode(
        "ascii"
    )
    parse(data)
    return data


def compare(raw, cache=0, overhead=0):
    number(cache, 0, 100)
    number(overhead, 0, 1000)
    rows = parse(raw)
    n, g, p = (sum(r[i] for r in rows) for i in (1, 2, 3))
    reused = sum((r[1] - r[2] - r[3]) * cache // 100 for r in rows)

    def cost(count, charge=False):
        return {
            "carts": count,
            "us": count * CART_US + (g * overhead * 1000 if charge else 0),
        }

    return {
        "periods": len(rows),
        "requests": n,
        "groups": g,
        "private": p,
        "cache": cache,
        "overhead": overhead,
        "individual": cost(n),
        "current": cost(n - reused),
        "best": cost(g + p),
        "shared": cost(g + p, True),
        "verified": cost(2 * g + p, True),
    }


def bounded(window, now, margin):
    """Require an authoritative half-open interval for the entire current amount's validity."""
    qp.fields(window, "start sampled stop frame")
    now = qp.timestamp(now)
    start, sampled, stop = [
        qp.timestamp(window[k]) for k in ("start", "sampled", "stop")
    ]
    number(margin, 0, 60000)
    f = window["frame"]
    qp.inspect(f)
    # Bound the decision even when the seller generated its response after the rule expired.
    until = min(f["until"], stop) - margin
    require(start <= sampled <= f["at"] <= now < until)
    require(now < sampled + qp.AGE - margin)
    return {**f, "until": min(until, sampled + qp.AGE - margin)}


def initialize(config, margin):
    return {
        "agent": qp.initialize(config),
        "margin": number(margin, 0, 60000),
        "edge": 0,
        "above": [],
        "sampled": 0,
        "window_id": None,
    }


def step(state, raw):
    agent = state["agent"]
    now = None
    window = None
    rev = agent["rev"]
    try:
        row = decode(raw)
        require(type(row) is dict)
        if "window" in row:
            qp.fields(row, "now window")
            now = qp.timestamp(row["now"])
            window = row["window"]
            f = bounded(window, now, state["margin"])
            digest = hashlib.sha256(encode(window)).hexdigest()
            if f["rev"] == rev:
                require(digest == state["window_id"])
            if f["rev"] > rev:
                require(window["sampled"] > max(state["sampled"], agent["barrier"]))
            out = qp.step(agent, encode({"now": now, "frame": f}))
        else:
            require("frame" not in row)
            out = qp.step(agent, raw)
    except qp.BAD:
        out = qp.step(agent, encode({"now": now, "dirty": None}))
    status = out["status"]
    # A known high price through an adjacent scheduled boundary is evidence of
    # a crossing. Never retain a displayable amount on the strength of this bit.
    if status in ("confirmed", "baseline"):
        state["sampled"] = window["sampled"]
        state["window_id"] = digest
        if (
            status == "baseline"
            and agent["rev"] == rev + 1
            and window["start"] == state["edge"]
            and now < state["edge"] + qp.AGE
        ):
            for name in state["above"]:
                if name in agent["caps"] and agent["total"] <= agent["caps"][name]:
                    agent["active"].append(name)
                    out["entered"].append(name)
                    out["inbox"][name] = {
                        "basket_minor": agent["total"],
                        "until": agent["until"],
                    }
            out["entered"].sort()
            if out["entered"]:
                out["status"] = "scheduled"
        proof = min(window["frame"]["until"], window["sampled"] + qp.AGE)
        state["edge"] = window["stop"] if proof >= window["stop"] else 0
        state["above"] = [
            name
            for name, cap in agent["caps"].items()
            if state["edge"] and agent["total"] > cap
        ]
    elif (
        status in ("hold", "retired", "refresh")
        or agent["now"] >= state["edge"] + qp.AGE
    ):
        state["edge"] = 0
        state["above"] = []
    else:
        state["above"] = [name for name in state["above"] if name in agent["caps"]]
    return out


def store(db, state):
    raw = encode(state)
    require(len(raw) <= 65536)
    db.execute(
        "INSERT OR REPLACE INTO warm VALUES(1,?,?)", (raw, hashlib.sha256(raw).digest())
    )


def init(path, config, margin):
    state = initialize(config, margin)
    with closing(qp.connect(path, True)) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(f"PRAGMA application_id={qp.APP}")
        db.execute(
            "CREATE TABLE warm (id INTEGER PRIMARY KEY, body BLOB, checksum BLOB)"
        )
        store(db, state)
        db.commit()


def apply(db, raw):
    db.execute("BEGIN IMMEDIATE")
    try:
        ((body, checksum),) = db.execute(
            "SELECT body,checksum FROM warm WHERE id=1"
        ).fetchall()
        require(type(body) is bytes and hashlib.sha256(body).digest() == checksum)
        state = decode(body)
        out = step(state, raw)
        store(db, state)
        db.commit()
        return out
    except BaseException:
        db.rollback()
        raise


def main(args, reader):
    if args == ["groups"]:
        yield groups(reader.read(LIMIT + 1))
        return
    if len(args) == 3 and args[0] == "cost":
        yield encode(
            compare(
                reader.read(LIMIT + 1), decimal(args[1], 100), decimal(args[2], 1000)
            )
        )
        return
    if len(args) == 3 and args[0] == "init":
        init(args[1], decode(reader.read(65537)), decimal(args[2], 60000))
        return
    if len(args) == 2 and args[0] == "follow":
        with closing(qp.connect(args[1])) as db:
            while raw := reader.readline(65537):
                yield encode(apply(db, raw))
                require(len(raw) <= 65536)
        return
    require(args in (["render"], ["read"]))
    while line := reader.readline(65537):
        require(len(line) <= 65536)
        if args == ["render"]:
            yield markup(decode(line))
        else:
            yield encode(extract(line.removesuffix(b"\n").removesuffix(b"\r"), "html"))


def run():
    try:
        for answer in main(sys.argv[1:], sys.stdin.buffer):
            sys.stdout.buffer.write(answer + b"\n")
            sys.stdout.buffer.flush()
    except qp.BAD + (OSError, qp.sqlite3.Error):
        sys.exit("hold")


if __name__ == "__main__":
    run()

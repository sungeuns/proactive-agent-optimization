"""One product, one guest delivery region, one agreed sampling time per day."""

import json

if __package__:
    from . import offerwatch_renew_reprice as bridge
else:
    import offerwatch_renew_reprice as bridge

MAX = 999_999_999
need = bridge.require
METHODS = ("previous", "median", "week", "third", "checked")
LABEL = {"median": "중앙값", "week": "일주일", "third": "세번째"}
SAMPLE = (0, 3, 5)


def amount(x):
    return type(x) is int and 0 < x <= MAX


def valid(past):
    need(
        type(past) is list
        and len(past) == 7
        and all(x is None or amount(x) for x in past)
    )


def read_days(raw):
    need(type(raw) is bytes and 0 < len(raw) <= 4096)
    lines = raw.decode("utf-8-sig").replace("\r\n", "\n").removesuffix("\n").split("\n")
    need(len(lines) == 9 and lines[0] == "day,total_krw")
    values = []
    for day, line in enumerate(lines[1:], -7):
        index, price = line.split(",")
        need(index == str(day))
        if price == "" and day < 0:
            values.append(None)
        else:
            need(
                price.isascii()
                and price.isdigit()
                and len(price) <= 9
                and price[0] != "0"
            )
            values.append(int(price))
    return values


def bounds(past):
    """Lower and upper possible third smallest. Missing prices never count as cheap."""
    valid(past)
    return [sorted(fill if x is None else x for x in past)[2] for fill in (1, MAX)]


def evidence(past, method):
    valid(past)
    need(method in METHODS)
    if method == "previous":
        return []
    if method == "week":
        return past.copy()
    if method == "median":
        return [None if None in past else sorted(past)[3]]
    lo, hi = bounds(past)
    return [lo] if lo == hi else [lo, hi]


def evaluate(prev, current, method, facts, cap, minimum, *, sample=None):
    """Private assessment. Only 'candidate' may proceed to a fresh cart check."""
    need(prev is None or amount(prev))
    need(all(amount(n) for n in (current, cap, minimum)))
    need(method in METHODS and type(facts) is list)
    conflict = False
    if method == "week":
        valid(facts)
        need(facts[-1] == prev)
    elif method == "previous":
        need(not facts)
    elif method == "median":
        need(len(facts) == 1 and (facts[0] is None or amount(facts[0])))
    else:
        need(len(facts) in (1, 2) and all(amount(x) for x in facts))
        need(len(facts) == 1 or facts[0] < facts[1])
        if method == "checked":
            need(type(sample) is list and len(sample) == len(SAMPLE))
            local = [None] * 6 + [prev]
            for i, v in zip(SAMPLE, sample, strict=True):
                local[i] = v
            lo, hi = bounds(local)
            conflict = hi < facts[0] or lo > facts[-1]

    if current > cap or (prev is not None and prev <= cap):
        return "skip"
    if prev is None:
        return "hold"
    if conflict:
        return "conflict"
    target = current + minimum
    if method == "week":
        support = sum(x is not None and x >= target for x in facts)
        possible = support + facts.count(None) if target <= MAX else 0
        return "candidate" if support >= 5 else "skip" if possible < 5 else "hold"
    if method == "previous":
        return "candidate" if prev >= target else "skip"
    if facts[0] is None:
        return "hold"
    return (
        "candidate" if facts[0] >= target else "skip" if facts[-1] < target else "hold"
    )


def public_method(method):
    need(method in METHODS)
    return "third" if method == "checked" else method


def totals(rows):
    bridge.validate(rows)
    need(all(row[7] == 1 and amount(sum(row[5:7])) for row in rows))
    return (sum(rows[0][5:7]) if len(rows) == 2 else None, sum(rows[-1][5:7]))


def encode(rows, fmt, method, facts):
    prev, current = totals(rows)
    name = public_method(method)
    evaluate(prev, current, name, facts, 1, 1)
    source = bridge.pack(rows, fmt)
    if name == "previous":
        return source
    if fmt == "html":
        body = " ".join("-" if v is None else str(v) for v in facts)
        return source + f"<p>지난7일 {LABEL[name]} {body}</p>".encode()
    return (
        source[:-1]
        + b","
        + json.dumps({name: facts}, separators=(",", ":")).encode()[1:]
    )


def publish(rows, fmt, method, past):
    valid(past)
    need(totals(rows)[0] == past[-1])
    return encode(rows, fmt, method, evidence(past, method))


def receive(raw, fmt, method):
    """The fixed layouts have the same facts. Reject trailing or duplicated data."""
    need(type(raw) is bytes and 0 < len(raw) <= 4096)
    name = public_method(method)
    if name == "previous":
        rows = bridge.unpack(raw, fmt)
        facts = []
    elif fmt == "html":
        source, sep, data = raw.partition(f"<p>지난7일 {LABEL[name]} ".encode())
        need(sep and data.endswith(b"</p>"))
        rows = bridge.unpack(source, fmt)
        facts = [None if x == b"-" else int(x) for x in data[:-4].split(b" ")]
    else:
        need(fmt == "json" and raw.startswith(b"{"))
        obj = json.loads(raw)
        need(type(obj) is dict and "rows" in obj and name in obj)
        rows, facts = obj["rows"], obj[name]
    need(encode(rows, fmt, method, facts) == raw)
    return rows, facts


def assess(raw, fmt, method, cap, minimum, *, sample=None):
    rows, facts = receive(raw, fmt, method)
    return evaluate(*totals(rows), method, facts, cap, minimum, sample=sample)

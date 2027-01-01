"""Offline next-observation eligibility after a public price cut. No live calls."""

import argparse
import json
import zipfile
from collections import Counter
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
PLAN = HERE / "research/catch-renew-attrition-plan.ko.md"
OUT = HERE / "results/measured/catch-renew-attrition.json"
ZIP = HERE / "artifacts/OfferWatch-UnseenData.zip"
FIRST_PIN = "dd916d8d9366f067350131dffedc49ab6699faaf410bc3c0d3ffdb9354f2ee9d"
RAW = "2c9f899cb70bcd9144540a65d29f44f010ca6d762cc03c9be59a3f67440957db"
BASE = "0891f335a84db199b84270f9cd0eca4e77f6af5e3e00bbc31f3cd1f7695325f7"
FIRST_RESULT = "fe33323fc92de0899f6229f0accfefb224f272b805c9ebc13b356d1c1bc46107"
PIN = "30a07c59d35331d74c2d1b9646c4384ef21e4d2a5fcf971bf6b97ede4d73a129"
RESULT = "e424716c01647acb0aac3022daa4bd5f8c2398e1051156fd4abf6cb69f7080e4"
SIZES = (1, 4, 12, 32)
RULES = ("single", "batch", "catalog", "drops", "changed", "folded")
MODES = ("origin", "client")
FEES = (0, 128, 512)
CATEGORIES = ("same", "lower", "partial_rise", "rebound", "missing")


def check(value):
    if not value:
        raise ValueError("Invalid eligibility replay")


def sha(blob):
    return sha256(blob).hexdigest()


def encode(x):
    return (
        json.dumps(x, sort_keys=True, allow_nan=False, separators=(",", ":")) + "\n"
    ).encode()


def load():
    from compression import zstd

    from . import catch_renew_unseen as u

    check(ZIP.resolve() == ZIP and sha(ZIP.read_bytes()) == RAW)
    panels = []
    with zipfile.ZipFile(ZIP) as z:
        for f in (
            "optional/catch_renew_unseen.py",
            "optional/catch_renew_unseen_fetch.py",
        ):
            check(z.read(f) == (HERE / f).read_bytes())
        manifest = z.read("results/measured/catch-renew-unseen.json")
        check(sha(manifest) == BASE)
        for meta in json.loads(manifest)["inputs"]:
            day = meta["day"]
            raw = z.read("artifacts/renew-unseen/coles-" + day + ".zst.part")
            check(sha(raw) == meta["sha256"] and len(raw) == 524288)
            body = zstd.ZstdDecompressor().decompress(raw, max_length=64 * 1024**2)
            check(len(body) < 64 * 1024**2)
            data, counters = u.parse(body.split(b"\n")[:-1])
            check(all(meta[k] == v for k, v in counters.items()))
            panels.append((day, data))
    check(len(panels) == 22)
    return panels


def classify(a, b, c):
    if c is None:
        return "missing"
    if c < b:
        return "lower"
    if c == b:
        return "same"
    return "partial_rise" if c < a else "rebound"


def cut(a, b, c):
    candidates = sorted(k for k in a.keys() & b.keys() if a[k][0] > b[k][0])
    main = dict.fromkeys(CATEGORIES, 0)
    ten = dict.fromkeys(("same", "cheaper", "raised_inside", "outside", "missing"), 0)
    label_changes = 0
    for key in candidates:
        old = a[key][0]
        price = b[key][0]
        current = c[key][0] if key in c else None
        cls = classify(old, price, current)
        main[cls] += 1
        if cls == "same" and b[key] != c[key]:
            label_changes += 1
        limit = old * 90 // 100
        if price <= limit:
            ten[
                "missing"
                if current is None
                else "outside"
                if current > limit
                else "raised_inside"
                if current > price
                else "same"
                if current == price
                else "cheaper"
            ] += 1
    tracked = {
        "ab": len(a.keys() & b.keys()),
        "lost_before": len(a.keys() - b.keys()),
        "appeared": len(b.keys() - a.keys()),
        "candidates": len(candidates),
        "changed": sum(k not in c or c[k][0] != p for k, (p, _) in b.items()),
        "added": len(c.keys() - b.keys()),
        "label_changes": label_changes,
    }
    return candidates, {"base": tracked, "main": main, "ten": ten}


def var(n):
    check(type(n) is int and n >= 0)
    body = bytearray()
    while n >= 128:
        body.append((n & 127) | 128)
        n >>= 7
    body.append(n)
    return bytes(body)


def read(buf):
    value = shift = 0
    for b in buf:
        value |= (b & 127) << shift
        if b < 128:
            check(not shift or b > 0)
            return value
        shift += 7
        check(shift < 63)
    raise ValueError("short number")


def request(positions):
    out = bytearray(var(len(positions)))
    last = -1
    for i in positions:
        check(i > last)
        out += var(i - last)
        last = i
    return bytes(out)


def read_ids(buf, n):
    count = read(buf)
    check(count <= n)
    indices = []
    for _ in range(count):
        delta = read(buf)
        position = (indices[-1] if indices else -1) + delta
        check(delta > 0 and position < n)
        indices.append(position)
    return indices


def coded(values, width):
    bits = bytearray((len(values) * width + 7) // 8)
    extra = bytearray()
    for i, (status, value) in enumerate(values):
        check(0 <= status < (1 << width) and (value > 0 if status == 3 else not value))
        bits[i * width // 8] |= status << ((i * width) % 8)
        if status == 3:
            extra += var(value)
    return bytes(bits + extra)


def packed(values, width):
    check(width in (1, 2))
    all_data = coded(values, width)
    indices = [i for i, r in enumerate(values) if r[0]]
    sparse = request(indices) + coded([values[i] for i in indices], width)
    return var(len(values)) + (
        b"\1" + sparse if len(sparse) < len(all_data) else b"\0" + all_data
    )


def unpack(data, width, n):
    check(width in (1, 2))
    bs = iter(data)
    check(read(bs) == n)
    fmt = next(bs, None)
    check(fmt in (0, 1))
    pos = read_ids(bs, n) if fmt else range(n)
    size = (len(pos) * width + 7) // 8
    body = bytes(next(bs, -1) for _ in range(size))
    result = [(0, 0)] * n
    for index, i in enumerate(pos):
        kind = (body[index * width // 8] >> ((index * width) % 8)) & ((1 << width) - 1)
        price = read(bs) if kind == 3 else 0
        result[i] = (kind, price)
    check(next(bs, None) is None and packed(result, width) == data)
    return result


def change(before, after):
    if after is None:
        return (2, 0)
    if before == after:
        return (0, 0)
    if before < after:
        return (1, 0)
    return (3, after)


def answer(before, entry):
    status, price = entry
    if status == 3:
        check(0 < price < before)
        return price
    check(status in (0, 1, 2) and price == 0)
    return (before, "outside", "unknown")[status]


def direct(ids, truth):
    if not ids:
        return 0, 0
    query = request(ids)
    check(read_ids(iter(query), len(truth)) == ids)
    body = packed([truth[i] for i in ids], 2)
    decoded = unpack(body, 2, len(ids))
    check(decoded == [truth[i] for i in ids])
    return 1, len(query) + len(body)


def lists(day, n, width):
    order = sorted(range(n), key=lambda i: sha256(f"{day}:{i}".encode()).digest())
    return [sorted(order[i : i + width]) for i in range(0, n, width)]


def packets(items, b, c, day):
    before = sorted(b)
    all_index = {key: i for i, key in enumerate(before)}
    states = [change(b[key][0], c[key][0] if key in c else None) for key in before]
    truth = [states[all_index[k]] for k in items]
    for key, entry in zip(items, truth, strict=True):
        amount = b[key][0]
        check(
            answer(amount, entry)
            == (
                "unknown"
                if key not in c
                else c[key][0]
                if c[key][0] <= amount
                else "outside"
            )
        )
    n = len(items)
    dirty = [(int(s != 0), 0) for s, _ in truth]
    folded = [(0, 0)] * 64
    for i, v in enumerate(dirty):
        if v[0]:
            folded[i % 64] = v
    tables = {"catalog": states, "drops": truth, "changed": dirty, "folded": folded}
    lengths = {}
    for key, values in tables.items():
        width = 1 if key in ("changed", "folded") else 2
        blob = packed(values, width)
        check(unpack(blob, width, len(values)) == values)
        lengths[key] = len(blob) if n else 0
    ordinals = sum(len(var(i)) for i in range(n))
    full_ordinals = sum(len(var(all_index[k])) for k in items)
    independent = [direct([i], truth) for i in range(n)]
    results = {}
    for width in SIZES:
        groups = lists(day, n, width)
        rows = {}
        for method in RULES:
            calls = size = inspected = 0
            if method == "single":
                inspected = calls = n
                size = sum(data for _, data in independent)
            elif method not in ("catalog", "drops"):
                for group in groups:
                    if method == "batch":
                        ids = group
                    elif method == "changed":
                        ids = [i for i in group if dirty[i][0]]
                    else:
                        ids = [i for i in group if folded[i % 64][0]]
                    check(all(truth[i][0] == 0 or i in ids for i in group))
                    request_count, body = direct(ids, truth)
                    calls += request_count
                    size += body
                    inspected += len(ids)
            rows[method] = [
                calls,
                inspected,
                size,
                lengths.get(method, 0),
                full_ordinals if method == "catalog" else ordinals,
            ]
        response = sum(len(packed([truth[i] for i in group], 2)) for group in groups)
        rows["saved"] = [len(groups), n, response, 0, 0]
        results[str(width)] = rows
    return results


def transition(plates):
    (prior, a), (day, b), (then, c) = plates
    candidates, facts = cut(a, b, c)
    return {
        "date": day,
        "prior": prior,
        "then": then,
        "counts": facts,
        "cost": packets(candidates, b, c, day),
    }


def bill(row, width, method, mode, fee):
    calls, objects, body, pub, initial = row["cost"][str(width)][method]
    clients = (row["counts"]["base"]["candidates"] + width - 1) // width
    pulls = (clients if mode == "client" else int(clients > 0)) if pub else 0
    total = calls + pulls
    return (total, objects, initial + body + pub * pulls + total * (16 + fee))


def cost(rows, width, method, mode, fee):
    return [
        sum(v)
        for v in zip(
            *(bill(row, width, method, mode, fee) for row in rows), strict=True
        )
    ]


def route(n, threshold):
    return "drops" if n <= threshold else "batch"


def by_size(rows, width, limit, mode, fee):
    return sum(
        bill(row, width, route(row["counts"]["base"]["candidates"], limit), mode, fee)[
            2
        ]
        for row in rows
    )


def summary(rows):
    totals = {
        name: dict(sum((Counter(row["counts"][name]) for row in rows), Counter()))
        for name in ("base", "main", "ten")
    }
    base = totals["base"]
    signal = sum(
        1
        for row in rows
        if row["counts"]["base"]["changed"] or row["counts"]["base"]["added"]
    )
    suppressed = sum(
        row["counts"]["main"]["same"] + row["counts"]["main"]["lower"]
        for row in rows
        if row["counts"]["base"]["changed"] or row["counts"]["base"]["added"]
    )
    return {
        "totals": totals,
        "edits": signal,
        "global_loss": suppressed,
        "price_only_loss": totals["main"].get("lower", 0),
        "terms_loss": base.get("label_changes", 0) + totals["main"].get("lower", 0),
    }


def analyze(frames):
    train = frames["train"]
    test = frames["test"]
    plans = {}
    for fee in FEES:
        by_width = {}
        for width in SIZES:
            side = {}
            for mode in MODES:
                costs = {m: cost(test, width, m, mode, fee) for m in RULES}
                learned = min(RULES, key=lambda m: cost(train, width, m, mode, fee)[2])
                best = min(RULES, key=lambda m: costs[m][2])
                limits = sorted(
                    {0, 10**6, *(t["counts"]["base"]["candidates"] for t in train)}
                )
                limit = min(limits, key=lambda n: by_size(train, width, n, mode, fee))
                side[mode] = {
                    "cost": costs,
                    "trained": learned,
                    "best": best,
                    "threshold": limit,
                    "switched": by_size(test, width, limit, mode, fee),
                }
            by_width[str(width)] = side
        plans[str(fee)] = by_width
    return {"summary": {k: summary(v) for k, v in frames.items()}, "plans": plans}


def replay():
    check(sha(PLAN.read_bytes()) == PIN)
    plates = load()
    frames = {
        name: [transition(plates[i : i + 3]) for i in range(offset, offset + 9)]
        for name, offset in (("train", 0), ("test", 11))
    }
    stored = {
        name: [{w: row["cost"][w].pop("saved") for w in row["cost"]} for row in rows]
        for name, rows in frames.items()
    }
    first = {
        "plan": FIRST_PIN,
        "zip": RAW,
        "source": BASE,
        "frames": frames,
        "results": analyze(frames),
    }
    check(sha(encode(first)) == FIRST_RESULT)
    first["extension"] = {
        "plan": PIN,
        "saved": stored,
        "groups": extension(frames, stored),
    }
    return first


def cache_bill(rows, width, fee, limit):
    check(limit > 0)
    total = 0
    for row in rows:
        clients = (row["counts"]["base"]["candidates"] + width - 1) // width
        _, _, _, pub, initial = row["cost"][str(width)]["drops"]
        total += initial + (pub + 16 + fee) * ((clients + limit - 1) // limit)
    return total


def crossing(rows, width, fee, target, factor):
    """First integral sharing level with the requested cost advantage."""
    low, high = (
        1,
        max((row["counts"]["base"]["candidates"] + width - 1) // width for row in rows),
    )

    def meets(k):
        x = cache_bill(rows, width, fee, k) * factor
        return x < target if factor == 1 else x <= target

    if not high or not meets(high):
        return None
    while low < high:
        mid = (low + high) // 2
        if meets(mid):
            high = mid
        else:
            low = mid + 1
    check(meets(low) and (low == 1 or not meets(low - 1)))
    return low


def extension(frames, stored):
    train, test = frames["train"], frames["test"]
    groups = {}
    for fee in FEES:
        scopes = {}
        for w in SIZES:
            batch = cost(test, w, "batch", "origin", fee)[2]
            saved = sum(
                p[str(w)][0] * (16 + fee) + p[str(w)][2] for p in stored["test"]
            )
            gates = {}
            for mode in MODES:
                limits = sorted(
                    {0, 10**6, *(t["counts"]["base"]["candidates"] for t in train)},
                    reverse=True,
                )
                k = min(limits, key=lambda n: by_size(train, w, n, mode, fee))
                gates[mode] = {"limit": k, "result": by_size(test, w, k, mode, fee)}
            scopes[str(w)] = {
                "saved": saved,
                "thresholds": {
                    arm: [crossing(test, w, fee, ref, q) for q in (1, 10, 100)]
                    for arm, ref in (("batch", batch), ("saved", saved))
                },
                "largest_tie": gates,
            }
        groups[str(fee)] = scopes
    return groups


def apply(before, ticket, version, index, entries):
    """A receipt is usable only for its original mapping and stated successor."""
    check(ticket == version and type(index) is int and 0 <= index < len(entries))
    return answer(before, entries[index])


def check_cost(row, saved):
    facts = row["counts"]
    for section in facts.values():
        check(all(type(n) is int and n >= 0 for n in section.values()))
    main = facts["main"]
    base = facts["base"]
    n = base["candidates"]
    check(n == sum(main.values()) and set(main) == set(CATEGORIES))
    check(base["label_changes"] <= main["same"] <= n <= base["ab"])
    check(n - main["same"] <= base["changed"] <= base["ab"] + base["appeared"])
    check(
        sum(facts["ten"].values()) <= n and facts["ten"]["missing"] <= main["missing"]
    )
    check(facts["ten"]["raised_inside"] <= main["partial_rise"])
    check(set(saved) == set(row["cost"]) == set(map(str, SIZES)))
    for w in SIZES:
        methods = row["cost"][str(w)]
        count = (n + w - 1) // w
        check(set(methods) == set(RULES))
        for k, v in methods.items():
            calls, inspected, body, pub, initial = v
            check(all(type(i) is int and i >= 0 for i in v))
            check(n <= initial and calls <= inspected <= n)
            check((pub > 0) == (k not in ("single", "batch") and n > 0))
            if k in ("drops", "catalog"):
                check(not (calls or body))
            if k in ("batch", "single"):
                check(inspected == n and calls == (n if k == "single" else count))
            if k != "catalog":
                check(initial == sum(len(var(t)) for t in range(n)))
            check(pub == row["cost"]["1"][k][3])
        check(methods["changed"][1] == n - main["same"] <= methods["folded"][1])
        check(methods["changed"][0] <= methods["folded"][0] <= count)
        reg = saved[str(w)]
        check(reg == [count, n, reg[2], 0, 0] and 0 <= reg[2] <= methods["batch"][2])
        if w == 1:
            check(methods["batch"] == methods["single"])


def validate(doc):
    plan = PLAN.read_bytes()
    check(doc["plan"] == FIRST_PIN == sha(plan.split("\n## 1차 뒤".encode())[0]))
    check(doc["zip"] == RAW and doc["source"] == BASE)
    add = doc["extension"]
    check(add["plan"] == sha(plan) == PIN)
    frames = doc["frames"]
    check(
        set(frames) == {"train", "test"}
        and frames["train"][-1]["then"] < frames["test"][0]["prior"]
    )
    for key, rows in frames.items():
        check(len(rows) == 9)
        for i, (r, s) in enumerate(zip(rows, add["saved"][key], strict=True)):
            check(r["prior"] < r["date"] < r["then"])
            if i:
                check(
                    rows[i - 1]["date"] == r["prior"]
                    and rows[i - 1]["then"] == r["date"]
                )
            check_cost(r, s)
    check(analyze(frames) == doc["results"])
    check(extension(frames, add["saved"]) == add["groups"])
    check(
        sha(encode({k: v for k, v in doc.items() if k != "extension"})) == FIRST_RESULT
    )
    check(sha(encode(doc)) == RESULT)
    return doc


def verify():
    raw = OUT.read_bytes()
    doc = json.loads(raw)
    check(encode(doc) == raw)
    return validate(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay",
        action="store_true",
        help="Read the local UnseenData archive using Python 3.14",
    )
    opts = parser.parse_args()
    data = verify()
    if opts.replay:
        check(encode(replay()) == encode(data))
    for key, report in data["results"]["summary"].items():
        print(key, report["totals"]["main"], "global loss", report["global_loss"])
    costs = data["results"]["plans"]["512"]["12"]
    print(
        "12 items: batch, public",
        [(k, v["cost"]["batch"][2], v["cost"]["drops"][2]) for k, v in costs.items()],
    )

"""Verify preserved, product-specific facts from offline OpenClaw and Hermes runs."""

import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from math import comb
from pathlib import Path

from . import catch_renew_firstgrid_extract_groups as groups
from . import catch_renew_firstgrid_extract_holdout as hold
from . import catch_renew_firstgrid_extract_live as lab

need, sha = lab.need, lab.sha
RESULT = lab.ROOT / "results/catch-renew-firstgrid-extract.json"
MAIN = RESULT.parent / "measured" / RESULT.name
GROUP = MAIN.with_name("catch-renew-firstgrid-extract-groups.json")
PIN = "3e65728853a5c756bb6f5834f9f843224886c3649276fb3c7ce1211948c6db2b"
HOLD = MAIN.with_name("catch-renew-firstgrid-extract-holdout.json")
HOLD_PIN = "015a4f522c20e2a5518f17ea6bf30b0622337c36d4fc3c95194e084f19ffb376"
GROUP_PIN = "fc09a731f967647bf36eaea16f2ea91586d5f12e7eb6a856db8460f02bf87887"
SKU = r"[0-9A-Za-z_-]{1,48}"
AMOUNT = r"[1-9]\d{0,2}(?:,\d{3}){0,3}"
DAY = r"\d{4}-\d\d-\d\d"
CLOCK = r"\d\d:\d\d:\d\d"
ISO = rf"{DAY}T{CLOCK}Z"
ITEM = re.compile(rf"상품 번호 ([1-9]\d*) · SKU ({SKU})")
PRICE = re.compile(rf"행사 가격 ({AMOUNT})원 · (재고 있음|품절)")
DATES = re.compile(rf"시작 ({ISO}) · 종료 ({ISO})")
ONE = re.compile(
    rf"([1-9]\d*) · ({SKU}) · ({AMOUNT})원 · (있음|품절) · ({CLOCK}) · ({CLOCK})(?: · .*)?"
)
SCRIPT = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.DOTALL)


def unique(pairs):
    need(len(pairs) == len(dict(pairs)))
    return dict(pairs)


def facts(pid, price, stock, start, stop):
    if not (re.fullmatch(ISO, start) and re.fullmatch(ISO, stop)):
        return None
    try:
        begin, end = (int(datetime.fromisoformat(s).timestamp()) for s in (start, stop))
    except (ValueError, OverflowError, OSError):
        return None
    if not 0 < begin < end:
        return None
    return (int(pid), int(price.replace(",", "")), stock, begin, end)


def single(entries):
    return {k: v[0] for k, v in entries.items() if len(v) == 1 and v[0] is not None}


def visible(raw):
    entries = defaultdict(list)
    lines = [line for line in raw.splitlines() if line]
    for pos, label in enumerate(lines):
        if marker := ITEM.fullmatch(label):
            pid, sku = marker.groups()
            value = None
            if pos + 2 < len(lines):
                price = PRICE.fullmatch(lines[pos + 1])
                dates = DATES.fullmatch(lines[pos + 2])
                if price and dates:
                    value = facts(
                        pid, price[1], price[2] == "재고 있음", dates[1], dates[2]
                    )
            entries[sku].append(value)
    return single(entries)


def compact(raw):
    lines = [line for line in raw.splitlines() if line]
    headers = [
        m[1]
        for line in lines
        if (m := re.fullmatch(rf"UTC ({DAY}) · {re.escape(groups.LABELS)}", line))
    ]
    if len(headers) != 1:
        return {}
    entries = defaultdict(list)
    for line in lines:
        marker = re.match(rf"^[1-9]\d* · ({SKU}) · ", line)
        if marker:
            value = None
            if record := ONE.fullmatch(line):
                pid, _, price, stock, start, end = record.groups()
                value = facts(
                    pid,
                    price,
                    stock == "있음",
                    headers[0] + "T" + start + "Z",
                    headers[0] + "T" + end + "Z",
                )
            entries[marker[1]].append(value)
    return single(entries)


def structured(scripts):
    """Parse the local Product graph subset only. Do not assume a matching order."""
    entries = defaultdict(list)
    if len(scripts) != 1:
        return {}
    try:
        data = json.loads(scripts[0], object_pairs_hook=unique)
        need(data["@context"] == "https://schema.org")
        for row in data["@graph"]:
            need(row["@type"] == "Product" and re.fullmatch(SKU, row["sku"]))
            offer = row["offers"]
            need(offer["@type"] == "Offer" and offer["priceCurrency"] == "KRW")
            stock = {
                "https://schema.org/InStock": True,
                "https://schema.org/OutOfStock": False,
            }[offer["availability"]]
            need(
                re.fullmatch("[1-9][0-9]*", row["productID"])
                and re.fullmatch("[1-9][0-9]*", offer["price"])
            )
            entries[row["sku"]].append(
                facts(
                    row["productID"],
                    offer["price"],
                    stock,
                    offer["validFrom"],
                    offer["validThrough"],
                )
            )
    except (ValueError, TypeError, KeyError):
        return {}
    return single(entries)


def trusted(visible_data, structured_data):
    return {
        key: value
        for key, value in visible_data.items()
        if structured_data.get(key) == value
    }


def outcomes(rows, seen):
    """Evaluate every requested SKU once, withholding missing or ambiguous entries."""
    out = Counter()
    for i, r in enumerate(rows):
        sku = r["sku"]
        expected = (r["id"], r["price"], r["stock"], r["start"], r["stop"])
        status = (
            "absent"
            if sku not in seen
            else "right"
            if seen[sku] == expected
            else "wrong"
        )
        out[status] += 1
        out["targets"] += 1
        if len(rows) > 1:
            third = ("front", "middle", "end")[3 * i // len(rows)]
            out[third + "Targets"] += 1
            out[third + "Right"] += int(status == "right")
    return out


def check_texts(doc):
    used = set()
    for page in doc["pages"]:
        if "dom" in page:
            used.add(page["dom"]["text"])
        for entry in page["fetch"]:
            used.add(entry["text"])
            if entry["saved"]:
                used.add(entry["saved"])
    need(set(doc["texts"]) == used)
    need(
        all(
            type(val) is str and val and key == sha(val)
            for key, val in doc["texts"].items()
        )
    )
    return doc["texts"]


def check_page(record, name, body, texts, short=False):
    need(
        record["name"] == name
        and record["source"] == sha(body)
        and record["bytes"] == len(body.encode())
    )
    states = record["fetch"]
    need(
        [(r["mode"], r["limit"]) for r in states]
        == [
            (mode, limit)
            for mode in lab.MODES
            for limit in ((1536,) if short else lab.CAPS)
        ]
    )
    full = {}
    for r in states:
        need(r["gets"] == 1 and r["extractor"] == "readability")
        need(len(texts[r["text"]]) < r["length"] <= (r["limit"] or 50000))
        need(r["truncated"] is (r["saved"] is not None))
        if short:
            full[r["mode"]] = r["saved"] or r["text"]
        if r["limit"] is None:
            need(not r["truncated"])
            full[r["mode"]] = r["text"]
        if r["truncated"]:
            need(len(r["reads"]) == 1 and r["reads"][0] >= len(texts[r["saved"]]))
            need(r["saved"] == full[r["mode"]])
            need(
                texts[r["saved"]].startswith(texts[r["text"]])
                and r["saved"] != r["text"]
            )
        else:
            need(r["text"] == full[r["mode"]] and not r["reads"])


def key(r):
    return r["mode"] + "/" + str(r["limit"] or "default")


def first(doc):
    v = doc["versions"]
    need(doc["sources"] == lab.sources())
    need(
        v["openclaw"] == lab.reader.skill_openclaw.VERSION
        and v["harness"] == lab.reader.hermes_times.HARNESS
        and v["hermes"] == lab.reader.hermes_times.COMMIT
    )
    texts = check_texts(doc)
    matched = {}
    edits = {}
    totals = Counter()
    layout = defaultdict(Counter)
    for record, (name, rows, body) in zip(doc["pages"], lab.fixtures(), strict=True):
        check_page(record, name, body, texts)
        need(record["protected"] == sha(lab.reader.locked(body)))
        scripts = SCRIPT.findall(body)
        need(record["dom"]["ld"] == list(map(sha, scripts)))
        text = visible(texts[record["dom"]["text"]])
        graph = structured(scripts)
        same = trusted(text, graph)
        totals["dom"] += 1
        normal = not name.startswith("edit/")
        if normal:
            n, order, typ = name.split("/")
            prefix = f"{n}/{typ}/"
            pair = n + "/" + order
            shape = (
                record["dom"]["text"],
                [(obs["text"], obs["saved"]) for obs in record["fetch"]],
            )
            if typ == "plain":
                need(not scripts)
                matched[pair] = shape
            else:
                need(matched[pair] == shape)
                totals["sameTextPagePairs"] += 1
                totals["sameTextFetchPairs"] += len(shape[1])
            for kind, seen in (("dom", text), ("graph", graph), ("agreement", same)):
                layout[prefix + kind].update(outcomes(rows, seen))
        else:
            control = edits[name] = {}
            for kind, seen in (("dom", text), ("graph", graph), ("agreement", same)):
                sku = outcomes(rows[:1], seen)
                control[kind] = next(k for k in ("right", "wrong", "absent") if sku[k])
                need(outcomes(rows[1:], seen)["right"] == len(rows) - 1)
            control["first"] = Counter()
            control["restored"] = Counter()
        for obs in record["fetch"]:
            totals["fetch"] += 1
            totals["read"] += len(obs["reads"])
            for phase, slot in (
                ("first", obs["text"]),
                ("restored", obs["saved"] or obs["text"]),
            ):
                seen = visible(texts[slot])
                if normal:
                    layout[prefix + key(obs) + "/" + phase].update(outcomes(rows, seen))
                else:
                    control[phase].update(outcomes(rows[:1], seen))
    return {"totals": totals, "regular": dict(layout), "controls": edits}


def second(doc, unseen=False):
    source = hold if unseen else groups
    need(doc["sources"] == source.sources())
    texts = check_texts(doc)
    table = defaultdict(Counter)
    totals = Counter()
    for record, (name, rows, body) in zip(doc["pages"], source.fixtures(), strict=True):
        check_page(record, name, body, texts, unseen)
        if unseen:
            family, mode, index = name.split("/")
            parse = visible if mode == "full" else compact
            stem = f"{family}/{mode}"
        else:
            family, mode, fmt, index = name.split("/")
            parse = compact if fmt == "short" else visible
            need(all(groups.group(r, mode) == int(index) for r in rows))
            stem = f"{family}/{mode}/{fmt}"
        totals["pages"] += 1
        for obs in record["fetch"]:
            totals["fetch"] += 1
            totals["read"] += len(obs["reads"])
            result = table[stem + "/" + key(obs)]
            raw = parse(texts[obs["text"]])
            after = parse(texts[obs["saved"] or obs["text"]])
            res = outcomes(rows, raw)
            result["first"] += res["right"]
            result["whole"] += res["right"] if not obs["truncated"] else 0
            result["wrong"] += res["wrong"]
            full = outcomes(rows, after)
            result["restored"] += full["right"]
            result["restoredWrong"] += full["wrong"]
            result["targets"] += len(rows)
            result["allGets"] += obs["gets"]
            result["allBytes"] += record["bytes"]
            result["allReads"] += len(obs["reads"])
            result["sumSingleBytes"] += record["bytes"] * len(rows)
            result["sumSingleReads"] += len(obs["reads"]) * len(rows)
            result["longest"] = max(result["longest"], len(rows))
    for value in table.values():
        need(value["targets"] == 100 and value["first"] <= value["restored"] <= 100)
    return {"totals": totals, "methods": dict(table)}


def held(data):
    result = second(data, True)
    sample = defaultdict(Counter)
    for entry, row in result["methods"].items():
        key = entry.split("/", 1)[1]
        total = sample[key]
        longest = total["longest"]
        total.update(row)
        total["longest"] = max(longest, row["longest"])
    need(len(sample) == 8 and all(s["targets"] == 800 for s in sample.values()))
    result["summary"] = dict(sample)
    return result


def budgets(doc):
    """Average over equally likely distinct lists. Return aggregate numerators to avoid FP ties."""
    panel = defaultdict(list)
    for record, (name, rows, _) in zip(doc["pages"], hold.fixtures(), strict=True):
        need(record["name"] == name)
        method = name.split("/")[1]
        need(
            all(
                len(r["reads"]) == len(record["fetch"][0]["reads"])
                for r in record["fetch"]
            )
        )
        panel[method].append(
            (len(rows), record["bytes"], len(record["fetch"][0]["reads"]))
        )
    need(
        len(panel) == 4
        and all(sum(size for size, _, _ in pages) == 800 for pages in panel.values())
    )
    samples = {}
    runs = {str(k): [] for k in (32, 256, 1024)}
    for n in range(1, 101):
        ways = comb(100, n)
        den = 8 * ways
        charges = {}
        for key, batch in panel.items():
            gets = body = reads = 0
            for size, amount, extra in batch:
                hit = ways - comb(100 - size, n)
                gets += hit
                body += amount * hit
                reads += extra * hit
            charges[key] = (gets, body, reads)
        if n in (1, 2, 4, 8, 16, 32, 64, 100):
            samples[str(n)] = {
                k: {
                    "getsMilli": round(g * 1000 / den),
                    "body": round(b / den),
                    "readsMilli": round(r * 1000 / den),
                }
                for k, (g, b, r) in charges.items()
            }
        for fixed, ranges in runs.items():
            winner = min(
                charges, key=lambda k: charges[k][1] + int(fixed) * charges[k][0]
            )
            if not ranges or ranges[-1]["best"] != winner:
                ranges.append({"first": n, "best": winner})
            ranges[-1]["last"] = n
    return {"sample": samples, "lowestBytes": runs}


def freeze(path, pin):
    raw = path.read_bytes()
    need(sha(raw) == pin)
    return json.loads(raw, object_pairs_hook=unique)


def replay():
    raw = freeze(MAIN, PIN)
    split = freeze(GROUP, GROUP_PIN)
    new = freeze(HOLD, HOLD_PIN)
    need(new["versions"] == split["versions"])
    need(all(raw["versions"][k] == v for k, v in split["versions"].items()))
    return {
        "sources": {
            "first": PIN,
            "second": GROUP_PIN,
            "unseen": HOLD_PIN,
            "scorer": sha(Path(__file__).read_bytes()),
            "costPlan": sha(
                (
                    lab.ROOT / "research/catch-renew-firstgrid-extract-cost.ko.md"
                ).read_bytes()
            ),
        },
        "versions": raw["versions"],
        "paired": first(raw),
        "partitioned": second(split),
        "unseen": held(new),
        "cost": budgets(new),
    }


def verify():
    result = replay()
    need(json.loads(RESULT.read_bytes(), object_pairs_hook=unique) == result)
    return result


if __name__ == "__main__":
    report = verify()
    print(
        json.dumps([report[k]["totals"] for k in ("paired", "partitioned", "unseen")])
    )

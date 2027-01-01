"""Historical public change masks, scoped interests and exact batch alternatives."""

import argparse
import csv
import json
import re
import struct
import zlib
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from multiprocessing import get_context
from pathlib import Path
from random import Random

from . import catch_renew_external as wool
from . import catch_renew_spacing as steam

ROOT = wool.ROOT
OUT = ROOT / "results/measured/catch-renew-changepass-data.json"
PLAN = ROOT / "research/catch-renew-changepass-data-plan.ko.md"
PIN = "46f047fc6b4647b0c1333ee88cc7998824389d8f25d7bbec444ec4377b669195"
REGIONS = ("wool", "steam")
SIZES = (64, 512, 4096)
WATCH = (1, 4, 16, 64)
DELAYS = (1, 3, 7)
TTL = (2, 4, 8)
DEVICES = 64
HEADER = 24
UNKNOWN = b"\xff" * 9
LAYOUT = ("raw", "positive", "negative", "blocks", "zlib")
DATASET = "https://github.com/scos-lab/steamcozy-prices/tree/110aaa2de166c1a62a1256f44dd756ae51ce1b54/data"


def check(ok):
    if not ok:
        raise ValueError("public change evidence mismatch")


def count(fields):
    return Counter(dict.fromkeys(fields, 0))


def digest(data):
    return sha256(data).hexdigest()


def encode(obj):
    return json.dumps(obj, separators=(",", ":"), sort_keys=True).encode()


def entries(name):
    if name == "steam":
        return steam.metadata()
    raw = wool.MANIFEST.read_bytes()
    check(name == "wool" and digest(raw) == wool.INPUT_SHA)
    days, store = wool.GROUPS["extension"]
    check(store == 1002)
    rows = [
        {
            k: r[k]
            for k in ("day", "url", "file", "length", "sha256", "rows", "start", "end")
        }
        for r in json.loads(raw)["files"]
        if r["day"] in days
    ]
    check(tuple(row["day"] for row in rows) == days)
    return rows


def wool_quote(item):
    price = item["price"]
    flag = item["inStoreAvailabilityInfo"]
    stock = flag.get("status") if flag else None
    promo = (item["promotionInfo"] or {}).get("type")
    ref = re.fullmatch(r"Was \$(\d+)\.(\d\d)", item["wasPrice"] or "")
    was = 100 * int(ref[1]) + int(ref[2]) if ref else 0
    check(was < 2**32)
    if type(price) is not int or not 0 < price < 2**32:
        price = 0
    bits = (
        (promo == "SPECIAL")
        | (item["isAvailable"] is True) << 1
        | (stock == "IN_STOCK") << 2
        | (flag is None) << 3
        | (item["memberPriceInfo"] is not None) << 4
        | (item["multiBuyPriceInfo"] is not None) << 5
        | (promo == "LOW_PRICE") << 6
        | (promo not in (None, "SPECIAL", "LOW_PRICE")) << 7
    )
    return struct.pack("<IIB", price, was, bits)


def wool_panel(folder, meta, audit):
    from compression import zstd

    data = (folder / "renew-external" / meta["file"]).read_bytes()
    check(len(data) == meta["length"] == wool.RANGE and digest(data) == meta["sha256"])
    raw = zstd.ZstdDecompressor().decompress(data, max_length=48 * 1024**2)
    check(len(raw) < 48 * 1024**2)
    lines = raw.split(b"\n")[:-1]
    audit["raw"] += len(lines)
    panel = {}
    eligible = set()
    for line in lines:
        item = json.loads(line)
        if item["store"] != 1002:
            continue
        audit["selected"] += 1
        key = item["productId"]
        check(type(key) is str and key)
        if key in panel:
            audit["duplicate"] += 1
            eligible.discard(key)
            panel[key] = UNKNOWN
            continue
        row = wool_quote(item)
        panel[key] = row
        if row[:4] == bytes(4):
            audit["invalid"] += 1
        elif wool.classify(item) == "discount":
            eligible.add(key)
    check(len(panel) == meta["rows"])
    return panel, eligible, meta["end"] * 1000


def digital_quote(currency, regular, price, pct, free):
    if (
        currency != "USD"
        or free != "0"
        or not all(s.isascii() and s.isdecimal() for s in (regular, price, pct))
    ):
        return UNKNOWN
    was, now, rate = map(int, (regular, price, pct))
    if not (0 < now <= was < 2**32 and rate <= 100 and (now < was) == (rate > 0)):
        return UNKNOWN
    return struct.pack("<IIB", now, was, rate)


def digital_panel(folder, meta, audit):
    path = folder / "renew-spacing" / Path(meta["path"]).name
    check(
        path.stat().st_size == meta["size"]
        and digest(path.read_bytes()) == meta["sha256"]
    )
    panel = {}
    eligible = set()
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        check(next(reader) == steam.earlier.source.HEADER)
        for app, region, currency, regular, price, pct, free in reader:
            if region != "us":
                continue
            audit["selected"] += 1
            check(app.isascii() and app.isdecimal() and int(app) > 0)
            if app in panel:
                audit["duplicate"] += 1
                eligible.discard(app)
                panel[app] = UNKNOWN
                continue
            item = digital_quote(currency, regular, price, pct, free)
            panel[app] = item
            if item == UNKNOWN:
                audit["invalid"] += 1
            elif item[-1]:
                eligible.add(app)
        audit["raw"] += reader.line_num - 1
    return panel, eligible, steam.earlier.stamp(meta["end"])


def positions(bits):
    while bits:
        bit = bits & -bits
        yield bit.bit_length() - 1
        bits ^= bit


def pack(values, width):
    acc = 0
    left = 0
    out = bytearray()
    for value in values:
        check(0 <= value < 1 << width)
        acc |= value << left
        left += width
        while left >= 8:
            out.append(acc & 255)
            acc >>= 8
            left -= 8
    if left:
        out.append(acc)
    return bytes(out)


def packed(bits, n):
    """A one-byte codec followed by the smallest exact mask body."""
    check(0 < n <= 4096 and 0 <= bits < 1 << n)
    raw = bits.to_bytes((n + 7) // 8, "little")
    best = b"\0" + raw
    width = max(1, (n - 1).bit_length())
    if n <= 16:
        return best
    for tag, m in ((1, bits), (2, bits ^ ((1 << n) - 1))):
        total = m.bit_count()
        if 3 + (total * width + 7) // 8 < len(best):
            best = bytes([tag]) + struct.pack("<H", total) + pack(positions(m), width)
    if n > 64:
        flags = 0
        nonzero = []
        for i in range(0, len(raw), 8):
            part = raw[i : i + 8]
            if any(part):
                flags |= 1 << (i // 8)
                nonzero.append(part)
        body = b"\x03" + flags.to_bytes((n + 511) // 512, "little") + b"".join(nonzero)
        if len(body) < len(best):
            best = body
        if len(best) > 11:
            compressed = b"\x04" + zlib.compress(raw, 9)
            if len(compressed) < len(best):
                best = compressed
    return best


def unpacked(data, n):
    """Read a bounded, locally produced comparison packet."""
    check(type(data) is bytes and data and 0 < n <= 4096)
    tag = data[0]
    body = data[1:]
    size = (n + 7) // 8
    if tag in (1, 2):
        check(len(body) >= 2)
        count = int.from_bytes(body[:2], "little")
        width = max(1, (n - 1).bit_length())
        check(count <= n and len(body) == 2 + (width * count + 7) // 8)
        codes = int.from_bytes(body[2:], "little")
        bits = 0
        prior = -1
        for _ in range(count):
            pos = codes & ((1 << width) - 1)
            check(prior < pos < n)
            prior = pos
            codes >>= width
            bits |= 1 << pos
        check(codes == 0)
        return bits if tag == 1 else bits ^ ((1 << n) - 1)
    if tag == 3:
        h = (n + 511) // 512
        flags = int.from_bytes(body[:h], "little")
        check(flags < 1 << ((n + 63) // 64) and len(body) >= h)
        raw = bytearray(size)
        for index in positions(flags):
            offset = index * 8
            length = min(8, size - offset)
            check(h + length <= len(body))
            raw[offset : offset + length] = body[h : h + length]
            h += length
        check(h == len(body))
        body = bytes(raw)
    elif tag == 4:
        obj = zlib.decompressobj()
        body = obj.decompress(body, size + 1)
        check(obj.eof and not obj.unused_data)
    else:
        check(tag == 0)
    check(len(body) == size and int.from_bytes(body, "little") < 1 << n)
    return int.from_bytes(body, "little")


def blob_size(data):
    return 1 + (
        min(len(data), len(zlib.compress(data, 9))) if len(data) > 10 else len(data)
    )


def transitions(pages, keys):
    """Unknown between any two plates demands a full check, even after recovery."""
    check(len(pages) == 8)
    deltas = []
    gaps = []
    final = []
    ages = [0] * len(keys)
    previous = [pages[0][k] for k in keys]
    for i, page in enumerate(pages[1:], 1):
        now = [page.get(k, UNKNOWN) for k in keys]
        changed = missing = compared = 0
        for index, (a, b) in enumerate(zip(previous, now, strict=True)):
            bit = 1 << index
            if b == UNKNOWN:
                missing |= bit
            if a == UNKNOWN or b == UNKNOWN or a != b:
                changed |= bit
                ages[index] = i
            if b != pages[0][keys[index]]:
                compared |= bit
        deltas.append(changed)
        gaps.append(missing)
        final.append(compared)
        previous = now
    return deltas, gaps, final, ages


def union(masks):
    value = 0
    for mask in masks:
        value |= mask
    return value


def age_signal(ages, base):
    return sum(1 << i for i, last in enumerate(ages) if last > base)


def history(deltas, ages, n):
    """Byte budget for all seven earlier anchors, same item order and latest date."""
    check(len(deltas) == 7 and len(ages) == n)
    suffix = [union(deltas[i:]) for i in range(7)]
    for i, mask in enumerate(suffix):
        check(age_signal(ages, i) == mask)
    separate = sum(len(packed(mask, n)) for mask in suffix)
    age_size = blob_size(pack(ages, 3))
    return {
        "windows": 1,
        "masks": separate,
        "ages": age_size,
        "minimum": 1 + min(age_size, separate),
        "joint": blob_size(
            b"".join(value.to_bytes(n // 8, "little") for value in suffix)
        ),
        "singleBase": len(packed(suffix[0], n)),
        "ageWins": int(age_size < separate),
        "separateWins": int(separate < age_size),
    }


METHODS = ("subset", "json", "fixed", "auto", "latest", "full", "conditional", "shared")
COSTS = (
    "clientBytes",
    "clientRequests",
    "originBytes",
    "originRequests",
    "checks",
    "exposed",
)
COUNTERS = (
    "clients",
    "asked",
    "changed",
    "missing",
    "returned",
    "returnedKnown",
    "late",
    "middle",
    "staleChecks",
    "expired2",
    "expired4",
    "expired8",
    "watchBlocks",
    "followups",
    "autoWin",
    "conditionalWin",
    "cold",
    "untrustedBytes",
)
PUBLIC = (
    "cohorts",
    "items",
    "changed",
    "missing",
    "returned",
    "returnedKnown",
    "late",
    "middle",
    "fixed",
    "auto",
    "json",
    "shared",
    "singleBase",
)
HISTORY = (
    "joint",
    "windows",
    "masks",
    "ages",
    "minimum",
    "singleBase",
    "ageWins",
    "separateWins",
)


def report():
    return {
        "public": count(PUBLIC),
        "encoding": count(LAYOUT),
        "devices": {
            str(w): {
                "traffic": count(COUNTERS),
                "plans": {m: count(COSTS) for m in METHODS},
            }
            for w in WATCH
        },
    }


def cohort():
    return {"history": count(HISTORY), "horizons": {str(d): report() for d in DELAYS}}


def json_prices(n, mask, start, lag, through):
    """Model the prototype's separate JSON head and record for each block."""
    payload = []
    for i in range(n // 64):
        name = f"seller{i:04d}"
        part = (mask >> (64 * i)) & ((1 << 64) - 1)
        head = {"scope": name, "seq": start + lag + 1, "at": through}
        changed = {
            "scope": name,
            "from": start + 1,
            "to": start + lag + 1,
            "through": through,
            "bits": f"{part:016x}",
            "complete": True,
        }
        payload.append(2 * HEADER + len(encode(head)) + len(encode(changed)))
    return payload


def add(row, client, requests, origin, up, checks, exposed):
    row["clientBytes"] += client
    row["clientRequests"] += requests
    row["originBytes"] += origin
    row["originRequests"] += up
    row["checks"] += checks
    row["exposed"] += exposed


def selected(prices, indices):
    return b"".join(prices[i] for i in indices)


def private_sizes(n, positions_mask, indices, changed, prices, ages):
    """Count one batch on endpoints with access to the chosen positions."""
    interest_size = len(packed(positions_mask, n))
    latest = selected(prices, indices)
    current = HEADER + interest_size + blob_size(latest)
    full = (
        HEADER + interest_size + blob_size(latest + pack((ages[i] for i in indices), 3))
    )
    changed_positions = positions_mask & changed
    follow = 0
    details = 0
    if changed_positions:
        details = blob_size(selected(prices, positions(changed_positions)))
        follow = HEADER + len(packed(changed_positions, n)) + details
    relevant = sum(
        1 << j for j, index in enumerate(indices) if changed_positions & (1 << index)
    )
    conditional = HEADER + interest_size + len(packed(relevant, len(indices))) + details
    return current, full, conditional, follow


def block_signal(blocks, n, touched, full_length):
    """Manifest subset requested in a single batch. A byte selects the reply scope."""
    check(blocks and n % 64 == 0 and min(blocks) >= 0 and max(blocks) < n // 64)
    if n == 64:
        return full_length
    selection = sum(1 << b for b in blocks)
    compact = 0
    for offset, b in enumerate(sorted(blocks)):
        compact |= ((touched >> (64 * b)) & ((1 << 64) - 1)) << (64 * offset)
    wire = len(packed(compact, 64 * len(blocks)))
    return len(packed(selection, n // 64)) + 1 + min(wire, full_length)


def view(out, panels, keys, deltas, gaps, final, start, lag, users, when):
    n = len(keys)
    public = out["public"]
    touched = union(deltas[:lag])
    missing = union(gaps[:lag])
    returned = touched & ~final[lag - 1]
    late = touched & ~union(deltas[: lag - 1])
    middle = (lag - 1) // 2
    omitted = touched & ~union(deltas[:middle] + deltas[middle + 1 : lag])
    masks = {
        "changed": touched,
        "missing": missing,
        "returned": returned,
        "returnedKnown": returned & ~missing,
        "late": late,
        "middle": omitted,
    }
    complete = packed(touched, n)
    check(unpacked(complete, n) == touched)
    out["encoding"][LAYOUT[complete[0]]] += 1
    public["cohorts"] += 1
    public["items"] += n
    for key, mask in masks.items():
        public[key] += mask.bit_count()
    ages = [0] * n
    for offset, mask in enumerate(deltas[:lag], 1):
        for index in positions(mask):
            ages[index] = offset
    prices = [panels[start + lag][0].get(k, UNKNOWN) for k in keys]
    json_costs = json_prices(n, touched, start, lag, when)
    public["singleBase"] += len(complete)
    public["json"] += sum(json_costs)
    packets = {
        "fixed": 2 * HEADER + n // 8,
        "auto": 2 * HEADER + len(complete),
        "shared": HEADER + blob_size(b"".join(prices) + pack(ages, 3)),
    }
    for method, amount in packets.items():
        public[method] += amount
    for width in WATCH:
        section = out["devices"][str(width)]
        stats = section["traffic"]
        plans = section["plans"]
        cached = set()
        for j, user in enumerate(users):
            indices = sorted(user[:width])
            interest = sum(1 << i for i in indices)
            affected = (interest & touched).bit_count()
            stats["clients"] += 1
            stats["asked"] += width
            for key, mask in masks.items():
                stats[key] += (mask & interest).bit_count()
            stats["staleChecks"] += width
            for ttl in TTL:
                stats["expired" + str(ttl)] += width if lag >= ttl else affected
            current, proof, conditional, follow = private_sizes(
                n, interest, indices, touched, prices, ages
            )
            asks = int(affected > 0)
            stats["followups"] += asks
            stats["autoWin"] += packets["auto"] + follow < proof
            stats["conditionalWin"] += conditional < packets["auto"] + follow
            stats["cold"] += 4 * n
            stats["untrustedBytes"] += packets["auto"] + proof
            for mode, cost, checks in (
                ("latest", current, width),
                ("full", proof, width),
                ("conditional", conditional, affected),
            ):
                add(plans[mode], cost, 1, cost, 1, checks, width)
            for method in ("fixed", "auto"):
                size = packets[method]
                add(
                    plans[method],
                    size + follow,
                    2 + asks,
                    follow + (size if j == 0 else 0),
                    asks + 2 * int(j == 0),
                    affected,
                    affected,
                )
            add(
                plans["shared"],
                packets["shared"],
                1,
                packets["shared"] if j == 0 else 0,
                int(j == 0),
                0,
                0,
            )
            blocks = {i // 64 for i in indices}
            stats["watchBlocks"] += len(blocks)
            partial = block_signal(blocks, n, touched, len(complete))
            wire = 2 * HEADER + partial + follow
            add(
                plans["subset"],
                wire,
                2 + asks,
                wire - (HEADER if j else 0),
                2 + asks - int(bool(j)),
                affected,
                affected,
            )
            request = sum(json_costs[k] for k in blocks)
            added = blocks - cached
            origin = sum(json_costs[k] for k in added)
            cached.update(added)
            add(
                plans["json"],
                request + follow,
                2 * len(blocks) + asks,
                origin + follow,
                2 * len(added) + asks,
                affected,
                affected,
            )


def evaluate(name, panels, start, keys, output):
    n = len(keys)
    pages = [panel for panel, _, _ in panels[start : start + 8]]
    deltas, gaps, final, ages = transitions(pages, keys)
    output["history"].update(history(deltas, ages, n))
    users = [
        Random(f"{name}/{start}/{n}/{j}").sample(range(n), max(WATCH))
        for j in range(DEVICES)
    ]
    for lag in DELAYS:
        when = panels[start + lag][2]
        view(
            output["horizons"][str(lag)],
            panels,
            keys,
            deltas,
            gaps,
            final,
            start,
            lag,
            users,
            when,
        )


def total(rows):
    if type(rows[0]) is int:
        return sum(rows)
    check(all(row.keys() == rows[0].keys() for row in rows))
    return {key: total([row[key] for row in rows]) for key in rows[0]}


def market(folder, name):
    read = wool_panel if name == "wool" else digital_panel
    audit = count(
        (
            "raw",
            "selected",
            "duplicate",
            "invalid",
            "pages",
            "starts",
            "large",
            "medium",
            "small",
        )
    )
    panels = [read(folder, meta, audit) for meta in entries(name)]
    audit["pages"] = len(panels)
    groups = {str(n): cohort() for n in SIZES}
    extra = cohort()
    for i, (_, eligible, _) in enumerate(panels[:-7]):
        audit["starts"] += 1
        sample = sorted(
            eligible, key=lambda k: sha256(f"{name}/{i}/{k}".encode()).digest()
        )
        if len(sample) >= 4096:
            audit["large"] += 1
            for n in SIZES:
                evaluate(name, panels, i, sample[:n], groups[str(n)])
        elif len(sample) >= 512:
            audit["medium"] += 1
            evaluate(name, panels, i, sample[:512], extra)
        else:
            audit["small"] += 1
    groups["all512"] = total([groups["512"], extra])
    return {"audit": audit, "groups": groups}


def sources():
    data = Path(__file__).read_bytes()
    tag = f'PIN = "{PIN}"'.encode()
    check(data.count(tag) == 1)
    return {
        "script": digest(data.replace(tag, b"PIN = " + b'""')),
        "plan": digest(PLAN.read_bytes()),
        "extension": digest(
            PLAN.with_name("catch-renew-changepass-data-extension.ko.md").read_bytes()
        ),
        "readers": {
            m.__name__: digest(Path(m.__file__).read_bytes())
            for m in (steam, steam.earlier, steam.earlier.source, wool)
        },
        "wool": {
            "source": wool.SITE,
            "credit": "libre.net.au Woolworths raw prices, CC0, accessed 2026-12-29.",
            "files": entries("wool"),
            "changes": "Store 1002 archive prefixes. Simulated public offer scopes, interests, changes and batch costs.",
        },
        "steam": {
            "source": DATASET,
            "credit": "scos-lab SteamCozy snapshots. US paid prices only.",
            "files": entries("steam"),
            "changes": "Simulated public offer scopes, interests, changes and batch costs. No stock or cart data.",
        },
        "wire": {
            "overhead": HEADER,
            "devices": DEVICES,
            "sizes": list(SIZES),
            "delays": list(DELAYS),
            "interest": list(WATCH),
            "expiry": list(TTL),
        },
    }


def raw(folder):
    with ProcessPoolExecutor(max_workers=2, mp_context=get_context("spawn")) as pool:
        jobs = {name: pool.submit(market, folder, name) for name in REGIONS}
        return {
            "sources": sources(),
            "panels": {name: job.result() for name, job in jobs.items()},
        }


def cache_origins(section, devices):
    """Public responses fetched once per device group. Private calls never shared."""
    check(devices in (1, 2, 4, 8, 16, 32, 64))
    n = section["public"]["auto"]
    return {
        width: row["plans"]["auto"]["clientBytes"] - (DEVICES - DEVICES // devices) * n
        for width, row in section["devices"].items()
    }


def natural(row):
    if isinstance(row, dict):
        check(row)
        for v in row.values():
            natural(v)
    else:
        check(type(row) is int and row >= 0)


def verify_touches(stats, asked, lag):
    changed = stats["changed"]
    check(changed <= asked)
    check(stats["returnedKnown"] <= stats["returned"] <= changed)
    check(stats["returned"] - stats["returnedKnown"] <= stats["missing"] <= changed)
    check(stats["returnedKnown"] + stats["missing"] <= changed)
    check(stats["late"] <= changed and stats["middle"] <= changed)
    if lag == 1:
        check(not stats["returned"] and stats["late"] == stats["middle"] == changed)


def verify_traffic(section, n, windows, lag):
    public = section["public"]
    check(set(public) == set(PUBLIC))
    check(public["cohorts"] == windows and public["items"] == windows * n)
    check(public["fixed"] == windows * (HEADER * 2 + n // 8))
    check(public["auto"] == windows * HEADER * 2 + public["singleBase"])
    check(public["auto"] <= public["fixed"] + windows)
    check(
        set(section["encoding"]) == set(LAYOUT)
        and sum(section["encoding"].values()) == windows
    )
    verify_touches(public, public["items"], lag)
    check(set(section["devices"]) == set(map(str, WATCH)))
    for width in WATCH:
        device = section["devices"][str(width)]
        stats = device["traffic"]
        methods = device["plans"]
        check(set(stats) == set(COUNTERS) and set(methods) == set(METHODS))
        clients = windows * DEVICES
        asked = clients * width
        change = stats["changed"]
        calls = stats["followups"]
        check(stats["clients"] == clients and stats["asked"] == asked)
        verify_touches(stats, asked, lag)
        check(calls <= min(change, clients) and change <= calls * width)
        check(stats["cold"] == 4 * n * clients)
        check(
            stats["untrustedBytes"]
            == public["auto"] * DEVICES + methods["full"]["clientBytes"]
        )
        check(stats["autoWin"] <= clients and stats["conditionalWin"] <= clients)
        check(stats["staleChecks"] == asked)
        for ttl in TTL:
            check(stats["expired" + str(ttl)] == (asked if lag >= ttl else change))
        check(clients <= stats["watchBlocks"] <= clients * min(width, n // 64))
        if width == n:
            check(
                all(
                    stats[key] == public[key] * DEVICES
                    for key in (
                        "changed",
                        "returned",
                        "missing",
                        "returnedKnown",
                        "late",
                        "middle",
                    )
                )
            )
        for label, plan in methods.items():
            check(set(plan) == set(COSTS))
            check(plan["originBytes"] <= plan["clientBytes"])
            check(plan["originRequests"] <= plan["clientRequests"])
            check(plan["clientBytes"] >= plan["clientRequests"] * HEADER)
            check(plan["originBytes"] >= plan["originRequests"] * HEADER)
            if label in ("latest", "full", "conditional"):
                check(plan["clientRequests"] == plan["originRequests"] == clients)
                check(plan["clientBytes"] == plan["originBytes"])
                check(plan["checks"] == (change if label == "conditional" else asked))
                check(plan["exposed"] == asked)
            elif label == "shared":
                check(plan["originBytes"] == public["shared"])
                check(plan["clientBytes"] == DEVICES * public["shared"])
                check(
                    plan["originRequests"] == windows
                    and plan["clientRequests"] == clients
                )
                check(not plan["exposed"] and not plan["checks"])
            else:
                check(plan["exposed"] == plan["checks"] == change)
                requests = (
                    2 * (stats["watchBlocks"] if label == "json" else clients) + calls
                )
                check(plan["clientRequests"] == requests)
                if label in ("auto", "fixed"):
                    check(plan["originRequests"] == 2 * windows + calls)
                    check(
                        plan["clientBytes"] - plan["originBytes"]
                        == (DEVICES - 1) * public[label]
                    )
        check(
            methods["fixed"]["clientBytes"] - public["fixed"] * DEVICES
            == methods["auto"]["clientBytes"] - public["auto"] * DEVICES
        )
        if n == 64:
            check(methods["subset"]["clientBytes"] == methods["auto"]["clientBytes"])
        check(cache_origins(section, 1)[str(width)] == methods["auto"]["clientBytes"])
        check(cache_origins(section, 64)[str(width)] == methods["auto"]["originBytes"])


def verify(doc):
    check(set(doc) == {"sources", "panels"} and doc["sources"] == sources())
    check(set(doc["panels"]) == set(REGIONS))
    natural(doc["panels"])
    for name, report in doc["panels"].items():
        audit = report["audit"]
        check(audit["pages"] == len(entries(name)))
        check(
            audit["pages"] - 7
            == audit["starts"]
            == audit["large"] + audit["medium"] + audit["small"]
        )
        check(
            audit["raw"] >= audit["selected"] >= audit["invalid"] + audit["duplicate"]
        )
        check(set(report["groups"]) == set(map(str, SIZES)) | {"all512"})
        for scope, co in report["groups"].items():
            n = 512 if scope == "all512" else int(scope)
            windows = audit["large"] + (audit["medium"] if scope == "all512" else 0)
            history = co["history"]
            check(set(history) == set(HISTORY) and history["windows"] == windows)
            check(history["ageWins"] + history["separateWins"] <= windows)
            check(
                history["minimum"] <= windows + min(history["masks"], history["ages"])
            )
            check(history["ages"] <= windows * (1 + n * 3 // 8))
            check(history["joint"] <= windows * (1 + 7 * n // 8))
            check(history["singleBase"] == co["horizons"]["7"]["public"]["singleBase"])
            check(set(co["horizons"]) == set(map(str, DELAYS)))
            prev = 0
            values = {str(w): 0 for w in WATCH}
            for lag in DELAYS:
                row = co["horizons"][str(lag)]
                verify_traffic(row, n, windows, lag)
                check(row["public"]["changed"] >= prev)
                prev = row["public"]["changed"]
                for w, device in row["devices"].items():
                    check(device["traffic"]["changed"] >= values[w])
                    values[w] = device["traffic"]["changed"]
        if audit["medium"] == 0:
            check(report["groups"]["all512"] == report["groups"]["512"])


def read():
    payload = OUT.read_bytes()
    check(digest(payload) == PIN)
    doc = json.loads(payload)
    verify(doc)
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Compare with all pinned local archive inputs using Python 3.14",
    )
    parser.add_argument("--archives", type=Path, default=ROOT / "artifacts")
    args = parser.parse_args()
    doc = read()
    if args.raw:
        check(raw(args.archives) == doc)
    samples = {}
    for name, report in doc["panels"].items():
        h = report["groups"]["4096"]["horizons"]
        one = h["1"]["devices"]["64"]
        samples[name] = {
            "clients": one["traffic"]["clients"],
            "asked": one["traffic"]["asked"],
            "changed": one["traffic"]["changed"],
            "bytes": {
                label: one["plans"][label]["clientBytes"]
                for label in ("full", "auto", "conditional")
            },
            "sevenReturnedKnown": h["7"]["public"]["returnedKnown"],
        }
    print(
        json.dumps(
            {
                "verified": "aggregate+raw" if args.raw else "aggregate",
                "samples": samples,
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()

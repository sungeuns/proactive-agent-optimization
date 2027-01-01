"""Replay seller refreshes with compressed bodies and modeled HTTP/1.1 messages.

Python 3.14 is needed only for the optional Zstandard dictionary measurements.
"""

import argparse
import base64
import gzip
import hashlib
import json
import random
from email.utils import formatdate
from pathlib import Path

from tools.woo_delta import make, packed, restore
from tools.woo_list import FORMAT, Invalid, encode, identifier, review

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results/price-refresh.json"
MARKET = "lab-kr"
AT = 1907557260
COUNTS = (100, 1000, 10000)
CASES = (
    "unchanged",
    "one",
    "cluster",
    "scattered",
    "ten_percent",
    "half",
    "all",
    "withdraw",
)
STEP = 20
ADVERTISE = [
    'Use-As-Dictionary: match="/prices"',
    "Vary: Accept-Encoding, Available-Dictionary",
]


def require(ok, label):
    if not ok:
        raise ValueError(label)


def hash_of(data):
    return hashlib.sha256(data).hexdigest()


def synthetic(count):
    rng = random.Random(915)
    return {
        "format": FORMAT,
        "market": MARKET,
        "currency": "KRW",
        "observed": AT,
        "until": AT + 30,
        "items": [
            [200001 + i, f"OW-{i:08}", rng.randrange(1000, 15001) * 100, 1]
            for i in range(count)
        ],
    }


def updated(old, directions):
    """Each non-missing direction controls one artificial movement, never actual price units."""
    rows = []
    for (key, sku, price, state), direction in zip(
        old["items"], directions, strict=True
    ):
        if direction is not None:
            amount = (
                price if not direction else (price // 2 if direction < 0 else price * 2)
            )
            rows.append([key, sku, amount, state])
    return old | {
        "items": rows,
        "observed": old["observed"] + STEP,
        "until": old["until"] + STEP,
    }


def scenario(count, case):
    if case not in CASES:
        raise ValueError("Unknown panel")
    sizes = {
        "unchanged": 0,
        "one": 1,
        "cluster": count // 100,
        "scattered": count // 100,
        "ten_percent": count // 10,
        "half": count // 2,
        "all": count,
        "withdraw": 1,
    }
    order = list(range(count))
    if case != "cluster":
        random.Random(193).shuffle(order)
    directions = [0] * count
    for i in order[: sizes[case]]:
        directions[i] = None if case == "withdraw" else -1 if i % 2 else 1
    return directions


def cost(path, body, clock, *, sent=(), received=(), encoding="gzip"):
    """One precise byte model, not a trace. None means an unchanged conditional reply."""
    accept = "gzip" if encoding == "gzip" else "dcz, gzip"
    request = [
        f"GET {path} HTTP/1.1",
        "Host: shop.invalid",
        "Accept-Encoding: " + accept,
        *sent,
    ]
    status = "304 Not Modified" if body is None else "200 OK"
    headers = [
        "HTTP/1.1 " + status,
        "Date: " + formatdate(clock, usegmt=True),
        "Cache-Control: private, max-age=30"
        if received == ADVERTISE
        else "Cache-Control: private, no-cache",
        *received,
    ]
    size = 0
    if body is not None:
        size = len(body)
        headers += [
            "Content-Type: application/json",
            f"Content-Encoding: {encoding}",
            f"Content-Length: {size}",
        ]
    overhead = sum(
        len(("\r\n".join(fields) + "\r\n\r\n").encode("ascii"))
        for fields in (request, headers)
    )
    return {"requests": 1, "body": size, "total": size + overhead}


def combined(*parts):
    return {k: sum(p[k] for p in parts) for k in ("requests", "body", "total")}


def validator(rows):
    return hash_of(encode(rows).encode("ascii"))


def conditional(path, old, rows, new):
    """Separate observation headers from public item content for a strong control."""
    key = validator(rows)
    prior = None if old is None else validator(old)
    sent = [] if prior is None else [f'If-None-Match: W/"{prior}"']
    received = [
        f'ETag: W/"{key}"',
        "X-Observed: " + str(new["observed"]),
        "X-Until: " + str(new["until"]),
    ]
    body = None if prior == key else packed(rows)
    return cost(path, body, new["observed"], sent=sent, received=received)


def segmented(old, new, width):
    """Revalidate each fixed page, or validate a directory and download only changed pages."""

    def chunks(doc):
        rows = doc["items"]
        return [rows[i : i + width] for i in range(0, len(rows), width)]

    pages = chunks(new)
    before = chunks(old) if old else []
    require(not old or len(before) == len(pages), "Unexpected page count")
    prior = [validator(r) for r in before]
    index = [validator(r) for r in pages]
    prefix = f"/prices/{width}/"
    directory = [conditional(prefix + "index", prior if old else None, index, new)]
    individual = []
    seen = []
    for i, page in enumerate(pages):
        left = before[i] if old else None
        path = prefix + str(i)
        individual.append(conditional(path, left, page, new))
        if old and prior[i] == index[i]:
            seen.extend(left)
        else:
            zipped = packed(page)
            directory.append(cost(path, zipped, new["observed"]))
            seen.extend(json.loads(gzip.decompress(zipped)))
    require(seen == new["items"], "Segment reconstruction mismatch")
    return combined(*individual), combined(*directory)


def dictionary(old, new):
    """Check a raw Zstandard dictionary round trip. No browser negotiation is implied."""
    from compression import zstd

    base = encode(old).encode("ascii")
    current = encode(new).encode("ascii")
    require(old["observed"] < new["observed"] < old["until"], "Expired dictionary")
    digest = hashlib.sha256(base).digest()
    known = base64.b64encode(digest).decode("ascii")
    table = zstd.ZstdDict(base, is_raw=True)
    header = bytes.fromhex("5e2a4d1820000000") + digest
    payload = header + zstd.compress(current, level=6, zstd_dict=table)
    require(
        zstd.decompress(payload, zstd_dict=table) == current,
        "Dictionary reconstruction mismatch",
    )
    return cost(
        "/prices",
        payload,
        new["observed"],
        encoding="dcz",
        sent=["Available-Dictionary: :" + known + ":"],
        received=ADVERTISE,
    )


def watch_rows(old):
    return [
        {"id": n, "sku": sku, "limit_krw": price * 8 // 10, "max_discount_krw": 0}
        for n, sku, price, _ in old["items"]
    ]


def evaluate(old, new, with_dict=True):
    message = make(old, new)
    blob = packed(message)
    actual = restore(
        old, json.loads(gzip.decompress(blob)), MARKET, new["observed"] + 1, 30
    )
    require(actual == new, "New snapshot differs")
    watches = watch_rows(old)
    decision = review(actual, watches, MARKET, new["observed"] + 1, 30)
    expected = review(new, watches, MARKET, new["observed"] + 1, 30)
    require(decision == expected, "Candidate list differs")
    before = {r[0]: r for r in old["items"]}
    changes = sum(r != before[r[0]] for r in new["items"])
    missing = len(before) - len(new["items"])
    require(len(decision["unknown"]) == missing, "Withdrawal not accounted for")
    costs = {
        "full": cost("/prices", packed(new), new["observed"]),
        "conditional": conditional("/prices/items", old["items"], new["items"], new),
        "delta": cost(
            "/refresh", blob, new["observed"], sent=["X-Base: " + identifier(old)]
        ),
    }
    # The first implementation reset on any withdrawal. Retain that control.
    costs["reset_on_missing"] = cost(
        "/refresh",
        packed(new) if missing else blob,
        new["observed"],
        sent=["X-Base: " + identifier(old)],
    )
    for width in (100, 1000):
        if width < len(before):
            costs[f"pages{width}"], costs[f"directory{width}"] = segmented(
                old, new, width
            )
    if with_dict:
        costs["dictionary"] = dictionary(old, new)
    return {
        "changes": changes,
        "missing": missing,
        "candidates": len(decision["confirm_cart"]),
        "mode": message.get("mode", "full"),
        "bytes_uncompressed": len(encode(message)),
        "costs": costs,
    }


def start(old):
    plain = cost("/prices", packed(old), old["observed"])
    # Charge dictionary advertisement on initial retrieval, too.
    dictionary_cost = cost(
        "/prices",
        packed(old),
        old["observed"],
        received=ADVERTISE,
    )
    costs = {
        "full": plain,
        "delta": plain,
        "reset_on_missing": plain,
        "dictionary": dictionary_cost,
        "conditional": conditional("/prices/items", None, old["items"], old),
    }
    for width in (100, 1000):
        if width < len(old["items"]):
            costs[f"pages{width}"], costs[f"directory{width}"] = segmented(
                None, old, width
            )
    return costs


def series(count, rounds=360, with_dict=True):
    """A fresh price every five seconds for half an hour, with optional local loss."""
    prior = synthetic(count)
    costs = start(prior)
    keys = (
        ("conditional", "delta", "dictionary")
        if with_dict
        else ("conditional", "delta")
    )
    total = {key: costs[key] for key in keys}
    sample = []
    # Lose a delivered result locally. On the next request the merchant knows
    # only the immediately preceding base. Every buyer still has an older base.
    loss = rounds // 3
    extra = None
    fallback = None
    for tick in range(1, rounds):
        index = (tick * 197) % count
        current = prior | {
            "observed": AT + 5 * tick,
            "until": AT + 5 * tick + 30,
            "items": prior["items"].copy(),
        }
        row = current["items"][index]
        current["items"][index] = row[:2] + [row[2] + 100, row[3]]
        patch = make(prior, current)
        blob = packed(patch)
        now = current["observed"]
        require(
            restore(prior, json.loads(gzip.decompress(blob)), MARKET, now, 30)
            == current,
            "Chain mismatch",
        )
        step = {
            "conditional": conditional(
                "/prices/items", prior["items"], current["items"], current
            ),
            "delta": cost("/refresh", blob, now, sent=["X-Base: " + identifier(prior)]),
        }
        if with_dict:
            step["dictionary"] = dictionary(prior, current)
        for key in keys:
            total[key] = combined(total[key], step[key])
        if tick == loss:
            fallback = prior
        if tick == loss + 1:
            try:
                restore(fallback, patch, MARKET, now, 30)
            except Invalid:
                pass
            else:
                raise ValueError("Missed base accepted")
            recovery = cost(
                "/refresh",
                packed(current),
                now,
                sent=["X-Base: " + identifier(fallback)],
            )
            require(
                restore(fallback, current, MARKET, now, 30) == current, "Bad recovery"
            )
            extra = recovery["total"] - step["delta"]["total"]
        if tick in (1, 9, 59, 119, rounds - 1):
            sample.append(
                {
                    "reads": tick + 1,
                    "including_initial": {k: total[k]["total"] for k in keys},
                }
            )
        prior = current
    return {
        "products": count,
        "reads": rounds,
        "seconds_between": 5,
        "rows_observed": count * rounds,
        "totals": total,
        "prefixes": sample,
        "lost_at": loss,
        "delta_with_one_loss": total["delta"]["total"] + extra,
    }


def synthetic_runs():
    result = {}
    for count in COUNTS:
        old = synthetic(count)
        cells = {
            case: evaluate(old, updated(old, scenario(count, case))) for case in CASES
        }
        result[str(count)] = {"initial": start(old), "cases": cells}
    return result


def historical():
    from .store_prices import INDEX, MANIFEST, scan, validate_files

    manifest = json.loads(MANIFEST.read_bytes())
    files = validate_files(manifest)
    us = INDEX["us"]
    previous = {}
    rng = random.Random(971)
    out = []
    old = synthetic(10000)
    for i, meta in enumerate(files):
        quotes, _ = scan(ROOT / "artifacts/steam", meta)
        prices = {k // 8: v for k, v in quotes.items() if k % 8 == us}
        if i % 9:
            selected = rng.sample(sorted(previous), 10000)

            def direction(key, prices=prices, previous=previous):
                if key not in prices:
                    return None
                return (prices[key] > previous[key]) - (prices[key] < previous[key])

            moves = [direction(key) for key in selected]
            measured = evaluate(old, updated(old, moves))
            require(measured["candidates"] == moves.count(-1), "Missing drops")
            out.append(
                {
                    "scan": i,
                    "before": len(previous),
                    "after": len(prices),
                    "down": moves.count(-1),
                    "up": moves.count(1),
                    "unchanged": moves.count(0),
                    **measured,
                }
            )
        previous = prices
    return {"manifest_sha256": hash_of(MANIFEST.read_bytes()), "pairs": out}


def run():
    import zlib
    from concurrent.futures import ProcessPoolExecutor

    from compression import zstd

    with ProcessPoolExecutor(max_workers=3) as pool:
        large = pool.submit(series, 10000)
        small = pool.submit(series, 100)
        history = pool.submit(historical)
        panels = synthetic_runs()
        print("Synthetic panels complete", flush=True)
        archive = history.result()
        print("Archive transfer complete", flush=True)
        sequences = [small.result(), large.result()]
    return {
        "zstd": zstd.zstd_version,
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
        "panels": panels,
        "archive": archive,
        "sequences": sequences,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    args_mode = parser.add_mutually_exclusive_group(required=True)
    args_mode.add_argument("--save", action="store_true")
    args_mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = run()
    output = json.dumps(data, sort_keys=True, indent=2) + "\n"
    if args.save:
        REPORT.write_text(output, encoding="utf8")
    elif REPORT.read_text(encoding="utf8") != output:
        raise SystemExit("Refresh evidence changed")
    print(data["sequences"])

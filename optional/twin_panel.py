"""Reconstruct identical daily states from HTML and JSON, full and incremental.
Only pinned local PriceCatcher inputs are read, and only on explicit request.
"""

import argparse
import csv
import gzip
import hashlib
import json
from decimal import Decimal
from xml.etree import ElementTree

from tools.sale_times import require, unique

from .basket_history import MONTHS as BASKET
from .directory_history import ROOT, SOURCES
from .mail_history import MONTHS as MAIL
from .url_history import PINS as URL

OUT = ROOT / "results/twin-panel.json"
PINS = {
    "2025-07": MAIL["2025-07"],
    "2026-08": URL["2026-08"],
    "2026-11": BASKET["2026-11"],
}
DAYS = 15
GAP = 8
WAYS = ("html_full", "html_delta", "json_full", "json_delta")
SHA = "b0f0c507dc2a5295ef76b470e64b89d2b153f16a73f9f751d86d646c06737d25"
HEADER = "<thead><tr><th>id</th><th>sen</th></tr></thead>"


def observed(month):
    path = SOURCES / f"pricecatcher_{month}.csv"
    with path.open("rb") as raw:
        require(hashlib.file_digest(raw, "sha256").hexdigest() == PINS[month])
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream, strict=True)
        require(next(rows) == ["date", "premise_code", "item_code", "price"])
        row = next(rows, None)
        for day in range(1, DAYS + 1):
            date = f"{month}-{day:02d}"
            seen = {}
            while row and row[0] == date:
                _, seller, item, value = row
                key = (int(seller), int(item))
                require(key not in seen)
                price = Decimal(value) * 100
                require(price == int(price) > 0)
                seen[key] = int(price)
                row = next(rows, None)
            require(seen and (row is None or row[0] > date))
            if day == 1:
                # Local aliases are assigned once before any subsequent observation is used.
                aliases = {key: i for i, key in enumerate(sorted(seen), 1)}
            yield len(seen), {aliases[k]: p for k, p in seen.items() if k in aliases}


def difference(prior, now):
    return {
        k: now.get(k) for k in prior.keys() | now.keys() if prior.get(k) != now.get(k)
    }


def encode(fmt, day, base, changes):
    records = sorted(changes.items())
    if fmt == "json":
        return json.dumps(
            {"day": day, "base": base, "prices": records}, separators=(",", ":")
        ).encode()
    require(fmt == "html")
    body = "".join(
        f"<tr><td>{key}</td><td>{value if value is not None else '-'}</td></tr>"
        for key, value in records
    )
    return (
        f"<table><caption>day {day} base {base}</caption>"
        + HEADER
        + f"<tbody>{body}</tbody></table>"
    ).encode()


def decode(fmt, raw):
    if fmt == "json":
        message = json.loads(raw, object_pairs_hook=unique)
        require(set(message) == {"day", "base", "prices"})
        return message["day"], message["base"], message["prices"]
    require(fmt == "html")
    # The benchmark produces fully closed, plain HTML tables with numeric cells.
    table = ElementTree.fromstring(raw)
    require(
        table.tag == "table" and [c.tag for c in table] == ["caption", "thead", "tbody"]
    )
    require([c.text for c in table[1][0]] == ["id", "sen"])
    a, d, b, s = table[0].text.split()
    require((a, b) == ("day", "base"))
    entries = []
    for row in table[2]:
        key, value = row
        require(row.tag == "tr" and key.tag == value.tag == "td")
        entries.append([int(key.text), None if value.text == "-" else int(value.text)])
    return int(d), int(s), entries


def apply(message, prior, revision, expected):
    day, base, rows = message
    require(type(day) is int and day == expected and type(base) is int)
    require(base == 0 or (revision == base == day - 1 and day > 1))
    state = prior.copy() if base else {}
    last = 0
    for key, price in rows:
        require(type(key) is int and key > last)
        last = key
        if price is None:
            require(base and key in state)
            del state[key]
        else:
            require(type(price) is int and price > 0 and state.get(key) != price)
            state[key] = price
    return state


def transfer(way, day, previous, state, delta):
    fmt, kind = way.split("_")
    incremental = kind == "delta" and day > 1
    base = day - 1 if incremental else 0
    payload = encode(fmt, day, base, delta if incremental else state)
    body = gzip.compress(payload, compresslevel=6, mtime=0)
    decoded = decode(fmt, gzip.decompress(body))
    require(decoded[1] == base)
    received = apply(decoded, previous, day - 1, day)
    require(received == state)
    return [len(payload), len(body)], decoded, received


def falls(previous, current):
    return {k for k, v in current.items() if k in previous and v < previous[k]}


def gap(day, early, missed, recovered):
    # The actual path is used solely to score the observations the receiver lacked.
    at_loss = falls(early, missed)
    at_recovery = falls(missed, recovered)
    span = falls(early, recovered)
    return {
        "lost_day": day,
        "missed_on_day": len(at_loss),
        "unconfirmed_next": len(at_recovery),
        "still_lower_next": len(at_loss & span),
        "absent_next": len(at_loss - recovered.keys()),
        "rebounded_next": len((at_loss & recovered.keys()) - span),
        "bridge_drops": len(span),
        "bridge_not_next_day_drops": len(span - at_recovery),
        "next_day_drops_not_bridged": len(at_recovery - span),
    }


def smaller(fmt, sizes):
    # Prefer full on a tie, including the registration day.
    return min((fmt + "_full", fmt + "_delta"), key=lambda way: sizes[way][1])


def adaptive(records, fmt):
    choices = [smaller(fmt, r["bytes"]) for r in records]
    volume = [r["bytes"][way][1] for r, way in zip(records, choices, strict=True)]
    return {
        "gzip": sum(volume),
        "gzip_later": sum(volume[1:]),
        "full_days": choices.count(fmt + "_full"),
        "full_days_later": choices[1:].count(fmt + "_full"),
        "delta_days": choices.count(fmt + "_delta"),
    }


def replay(days):
    records = []
    losses = []
    previous = older = {}
    clients = {key: {} for key in WAYS}
    adaptive_clients = {"html": {}, "json": {}}
    for day, (volume, now) in enumerate(days, 1):
        delta = difference(previous, now)
        counts = {
            "source_rows": volume,
            "current": len(now),
            "added": len(now.keys() - previous.keys()),
            "removed": len(previous.keys() - now.keys()),
            "down": len(falls(previous, now)),
            "up": len(falls(now, previous)),
            "changes": len(delta),
        }
        messages = {}
        sizes = {}
        for way in WAYS:
            sizes[way], messages[way], clients[way] = transfer(
                way, day, clients[way], now, delta
            )
        for fmt, old in adaptive_clients.items():
            best = smaller(fmt, sizes)
            adaptive_clients[fmt] = apply(messages[best], old, day - 1, day)
            require(adaptive_clients[fmt] == now)
        records.append({"counts": counts, "bytes": sizes})
        if day >= 3:
            # One omitted day per independent replay. Restore from the full response
            # at day+1 and merge back into the verified trajectory from there.
            for fmt in ("html", "json"):
                full = messages[fmt + "_full"]
                require(apply(full, older, day - 2, day) == now)
                try:
                    apply(messages[fmt + "_delta"], older, day - 2, day)
                except ValueError:
                    pass
                else:
                    raise ValueError("A patch was accepted with a missing predecessor")
            losses.append(gap(day - 1, older, previous, now))
        older, previous = previous, now
    return {"daily": records, "losses": losses}


def measure():
    result = {}
    for month, pin in PINS.items():
        result[month] = {"sha256": pin, **replay(observed(month))}
        print(month, "round trips complete", flush=True)
    return result


def costs(records, way, lost):
    """Charge the dropped attempt to the sender. Replace the next patch if possible."""
    packets = [r["bytes"][way] for r in records]
    initial = packets[0][1]
    total = sum(gzip_size for _, gzip_size in packets)
    full = way.split("_")[0] + "_full"
    replacement = records[lost]["bytes"][full][1]
    saved = packets[lost][1]
    sent = total + replacement - saved
    return {
        "raw": sum(raw for raw, _ in packets),
        "gzip": total,
        "gzip_later": total - initial,
        "lost_gzip": packets[lost - 1][1],
        "next_full_gzip": replacement,
        "recovery_extra_gzip": replacement - saved,
        "sent_gzip": sent,
        "received_gzip": sent - packets[lost - 1][1],
        "sent_if_gap_found_late_gzip": total + (replacement if way != full else 0),
    }


def totals(rows):
    """Sum disjoint monthly cohorts. Every row is a single scenario."""
    cols = next(iter(rows)).keys()
    require(all(r.keys() == cols for r in rows))
    return {k: sum(r[k] for r in rows) for k in cols}


def period(months, lost=GAP):
    profiles = list(months.values())
    evidence = totals([r["counts"] for m in profiles for r in m["daily"]])
    enrolled = sum(m["daily"][0]["counts"]["current"] for m in profiles)
    scores = totals(
        [
            {k: v for k, v in m["losses"][lost - 2].items() if k != "lost_day"}
            for m in profiles
        ]
    )
    scores["confirmed_down"] = (
        evidence["down"] - scores["missed_on_day"] - scores["unconfirmed_next"]
    )
    return {
        "lost_day": lost,
        "enrolled": enrolled,
        "observations": evidence,
        "loss": scores,
        "smaller": {
            fmt: totals([adaptive(m["daily"], fmt) for m in profiles])
            for fmt in ("html", "json")
        },
        "methods": {
            way: totals([costs(m["daily"], way, lost) for m in profiles])
            for way in WAYS
        },
    }


def table(months):
    require(set(months) == set(PINS))
    for month, profile in months.items():
        require(
            set(profile) == {"sha256", "daily", "losses"}
            and profile["sha256"] == PINS[month]
        )
        records, losses = profile["daily"], profile["losses"]
        require(len(records) == DAYS and len(losses) == DAYS - 2)
        n = previous = 0
        for day, rec in enumerate(records, 1):
            require(set(rec) == {"counts", "bytes"} and set(rec["bytes"]) == set(WAYS))
            obs = rec["counts"]
            require(
                set(obs)
                == {
                    "source_rows",
                    "current",
                    "added",
                    "removed",
                    "down",
                    "up",
                    "changes",
                }
            )
            require(all(type(v) is int and v >= 0 for v in obs.values()))
            if day == 1:
                n = obs["source_rows"]
                require(n == obs["current"] > 0)
                for fmt in ("html", "json"):
                    require(rec["bytes"][fmt + "_full"] == rec["bytes"][fmt + "_delta"])
            require(obs["current"] <= min(n, obs["source_rows"]))
            require(obs["current"] == previous + obs["added"] - obs["removed"])
            require(obs["added"] <= n - previous and obs["removed"] <= previous)
            require(
                obs["changes"]
                == obs["added"] + obs["removed"] + obs["down"] + obs["up"]
                <= n
            )
            require(obs["down"] + obs["up"] <= previous - obs["removed"])
            for sizes in rec["bytes"].values():
                require(
                    len(sizes) == 2 and all(type(v) is int and v > 0 for v in sizes)
                )
            previous = obs["current"]
        for day, g in enumerate(losses, 2):
            require(all(type(v) is int and v >= 0 for v in g.values()))
            require(day == g["lost_day"])
            require(g["missed_on_day"] == records[day - 1]["counts"]["down"])
            require(g["unconfirmed_next"] == records[day]["counts"]["down"])
            require(
                g["missed_on_day"]
                == g["still_lower_next"] + g["absent_next"] + g["rebounded_next"]
            )
            require(g["bridge_drops"] >= g["still_lower_next"])
            require(
                g["bridge_drops"] - g["bridge_not_next_day_drops"]
                == g["unconfirmed_next"] - g["next_day_drops_not_bridged"]
                >= 0
            )
    scenarios = [period(months, d) for d in range(2, DAYS)]
    return {
        "each": {m: period({m: p}) for m, p in months.items()},
        "pooled": scenarios[GAP - 2],
        "sensitivity": [
            {
                "day": s["lost_day"],
                "confirmed_down": s["loss"]["confirmed_down"],
                "missed_on_day": s["loss"]["missed_on_day"],
                "sent_gzip": {k: r["sent_gzip"] for k, r in s["methods"].items()},
            }
            for s in scenarios
        ],
    }


def build():
    months = measure()
    return {"months": months, **table(months)}


def verify():
    raw = OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == SHA)
    saved = json.loads(raw, object_pairs_hook=unique)
    require(saved == {"months": saved["months"], **table(saved["months"])})
    return saved


def main():
    args = argparse.ArgumentParser(description=__doc__)
    options = args.add_mutually_exclusive_group()
    options.add_argument("--write", action="store_true")
    options.add_argument("--crosscheck", action="store_true")
    flags = args.parse_args()
    if flags.write:
        result = build()
        content = (json.dumps(result, sort_keys=True, indent=2) + "\n").encode()
        OUT.write_bytes(content)
        print(hashlib.sha256(content).hexdigest())
    else:
        result = verify()
        if flags.crosscheck:
            require(build() == result)
    print(json.dumps(result["pooled"], sort_keys=True))


if __name__ == "__main__":
    main()

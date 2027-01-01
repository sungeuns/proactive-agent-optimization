"""Offline lossless index and full notice deltas for the public PromoFull archive."""

import argparse
import gzip
import hashlib
import json
from collections import defaultdict
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require, unique

from . import lantern_window_history as w

OUT = w.OUT.with_name("lantern-window-edges.json")
PLAN = w.PLAN.with_name("lantern-window-edges-plan.ko.md")
PIN = "6f5568ea4dc339176e3def8cafa1c1cdc9ce90a4a6bdb45d99643da936ab2d31"
MODES = ("sku", "promotion", "links", "full", "runs", "initial")
FIELDS = (
    "changed",
    "new_link",
    "headers",
    "members",
    "invalidated",
    "only_header",
    "copied",
    "explicit",
    "initial_rows",
    *(field for mode in MODES for field in (mode + "_raw", mode + "_gzip")),
)


def sources():
    return {p.name: w.digest(p) for p in (PLAN, w.OUT, Path(w.__file__))}


def compact(value):
    return json.dumps(
        value, ensure_ascii=False, separators=(",", ":"), sort_keys=False
    ).encode()


def receive(compressed, expected):
    """Local fixture envelope only. The host already holds the exact base."""
    binding, packet = json.loads(gzip.decompress(compressed), object_pairs_hook=unique)
    require(binding == expected)
    return packet


def measure(packet, info):
    body = compact([info, packet])
    compressed = gzip.compress(body, compresslevel=6, mtime=0)
    copy = receive(compressed, info)
    require(copy == packet)
    return copy, [len(body), len(compressed)]


def snapshot(path, ref):
    """Capture all previously hashed condition fields, excluding update labels."""
    data = {}

    class Capture(w.h.a.Snapshot):
        def add(self, row, match):
            had_blank_rate = row.get("discountrate") == "''"
            super().add(row, match)
            # Snapshot also constructs a secondary normal form after hashing.
            if had_blank_rate:
                row["discountrate"] = "''"
            k = (row["chainid"], row["storeid"], row["promotionid"])
            if k in self.offers and k not in self.blocked:
                data.setdefault(k, row)

    with patch.object(w.h.a, "Snapshot", Capture):
        day, observed, _ = w.read(path, ref)
    states = {}
    for branch, products in observed.items():
        index = {}
        bodies = {}
        members = defaultdict(set)
        for code, events in products.items():
            for pid, (offer, _, _) in events.items():
                if pid not in index:
                    raw = data[(*branch, pid)]
                    require(
                        hashlib.sha256(
                            json.dumps(raw, sort_keys=True).encode()
                        ).digest()
                        == offer.terms
                    )
                    a, b = str(offer.start), str(offer.end)
                    index[pid] = [a, b, offer.terms.hex()]
                    bodies[pid] = [a, b, raw]
                members[pid].add(code)
        states[branch] = index, dict(members), bodies
    return day, states


def invert(headers, members):
    require(headers.keys() == members.keys())
    result = {}
    for pid, items in members.items():
        require(items)
        for code in items:
            result.setdefault(code, {})[pid] = headers[pid]
    return result


def delta(before, after):
    return {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}


def sku_rows(index, ids):
    return [
        [code, sorted([p, m] for p, m in index.get(code, {}).items())]
        for code in sorted(ids)
    ]


def apply_items(before, rows):
    out = before.copy()
    for item, records in rows:
        if records:
            out[item] = dict(records)
        else:
            del out[item]
    return out


def shared(old, new):
    headers, groups, _ = old
    current, now, _ = new
    changes = sorted(delta(headers, current))
    require(delta(groups, now) <= set(changes))
    refresh = []
    events = []
    edges = []
    for key in changes:
        refresh.append([key, current.get(key), sorted(now.get(key, ()))])
        events.append([key, current.get(key)])
        if key in now:
            before = groups.get(key, set())
            edges.extend([key, x, 0] for x in sorted(before - now[key]))
            edges.extend([key, x, 1] for x in sorted(now[key] - before))
    return refresh, [events, edges]


def replace(old, rows):
    heads, groups, _ = old
    h = heads.copy()
    g = groups.copy()
    for key, value, items in rows:
        if value is None:
            del h[key]
            del g[key]
        else:
            h[key] = value
            g[key] = set(items)
    return h, g


def apply_shared(old, packet):
    """Stage a branch transaction. Invalidate both old and final memberships."""
    heads, groups, _ = old
    h = heads.copy()
    g = groups.copy()
    events, edges = packet
    touched = set()
    affected = set()
    for key, value in events:
        require(key not in touched)
        touched.add(key)
        affected.update(groups.get(key, ()))
        if value is None:
            del h[key]
            del g[key]
        else:
            h[key] = value
            g[key] = set(groups.get(key, ()))
    seen = set()
    for key, code, add in edges:
        require(key in touched and key in g and (key, code) not in seen)
        require(type(add) is int and add in (0, 1) and (code in g[key]) == (add == 0))
        seen.add((key, code))
        if add:
            g[key].add(code)
        else:
            g[key].remove(code)
    for key in touched & g.keys():
        require(g[key])
        affected.update(g[key])
    return h, g, affected


def split(body):
    """Expose an ordered item array iff the exact nested source can be restored."""
    row = body[2].copy()
    column = "groups" if "groups" in row else "promotionitems"
    packed = row.pop(column)
    obj = json.loads(packed, object_pairs_hook=unique)
    block = obj
    path = []
    for candidate in ("group", "promotionitems"):
        if candidate in block:
            path.append(candidate)
            block = block[candidate]
    field = "promotionitem" if "promotionitem" in block else "item"
    items = block[field]
    if type(items) is not list or json.dumps(obj) != packed:
        return None
    block[field] = None
    return [body[0], body[1], row, column, obj, [*path, field]], items


def encode_runs(prior, values):
    positions = {compact(v): i for i, v in enumerate(prior)}
    encoded = []
    for value in values:
        require(type(value) is dict)
        pos = positions.get(compact(value))
        if pos is None:
            encoded.append(value)
        elif encoded and isinstance(encoded[-1], list) and sum(encoded[-1]) == pos:
            encoded[-1][1] += 1
        else:
            encoded.append([pos, 1])
    return encoded


def full_packets(before, after):
    entire = []
    runs = []
    copied = literal = 0
    for key in sorted(delta(before, after)):
        body = after.get(key)
        entire.append([key, body])
        if body is not None and key in before:
            current = split(body)
            old = split(before[key])
            if current and old:
                meta, items = current
                stream = encode_runs(old[1], items)
                copied += sum(op[1] for op in stream if type(op) is list)
                literal += sum(type(op) is dict for op in stream)
                runs.append([key, meta, stream])
                continue
        runs.append([key, body])
    return entire, runs, copied, literal


def apply_full(before, rows):
    out = before.copy()
    for key, value, *extra in rows:
        if extra:
            (stream,) = extra
            old = split(before[key])[1]
            a, b, row, col, wrapper, path = value
            wrapper = deepcopy(wrapper)
            target = wrapper
            for step in path[:-1]:
                target = target[step]
            data = []
            for op in stream:
                if type(op) is dict:
                    data.append(op)
                else:
                    i, n = op
                    require(
                        type(i) is int
                        and type(n) is int
                        and i >= 0
                        and 0 < n <= len(old) - i
                    )
                    data.extend(old[i : i + n])
            target[path[-1]] = data
            value = [a, b, {**row, col: json.dumps(wrapper)}]
        if value is None:
            del out[key]
        else:
            out[key] = value
    return out


def compare(before, after, info, initial):
    prev = invert(*before[:2])
    current = invert(*after[:2])
    changed = delta(prev, current)
    new = {s for s in current if current[s].keys() - prev.get(s, {}).keys()}
    direct, n1 = measure(sku_rows(current, changed), info)
    require(apply_items(prev, direct) == current)
    replace_rows, updates = shared(before, after)
    direct_heads, n2 = measure(replace_rows, info)
    require(replace(before, direct_heads) == after[:2])
    patch_rows, n3 = measure(updates, info)
    h, g, invalid = apply_shared(before, patch_rows)
    require((h, g) == after[:2] and invert(h, g) == current and invalid == changed)
    full, runs, copied, literal = full_packets(before[2], after[2])
    require(len(full) == len(replace_rows))
    raw, n4 = measure(full, info)
    delta_payload, n5 = measure(runs, info)
    require(
        apply_full(before[2], raw) == after[2]
        and apply_full(before[2], delta_payload) == after[2]
    )
    if initial:
        raw, n6 = measure(
            [[k, before[2][k]] for k in sorted(before[2])], [*info[:2], None, info[2]]
        )
        require(apply_full({}, raw) == before[2])
    else:
        n6 = [0, 0]
    only = sum(
        key in before[0] and key in after[0] and before[1][key] == after[1][key]
        for key, _ in updates[0]
    )
    return [
        len(changed),
        len(new),
        len(updates[0]),
        len(updates[1]),
        len(invalid),
        only,
        copied,
        literal,
        len(before[0]) if initial else 0,
        *n1,
        *n2,
        *n3,
        *n4,
        *n5,
        *n6,
    ]


def flat(windows):
    return [r for rows in windows.values() for r in rows]


def summarize(rows):
    maps = [dict(zip(FIELDS, r, strict=True)) for r in rows]
    totals = {k: sum(m[k] for m in maps) for k in FIELDS}
    for m in maps:
        require(all(type(v) is int and v >= 0 for v in m.values()))
        require(
            m["new_link"] <= m["changed"] == m["invalidated"]
            and m["headers"] >= m["only_header"]
        )
        require(m["headers"] + m["members"] > 0 or not m["changed"])
        for mode in MODES:
            require(
                (m[mode + "_raw"] > 0 and m[mode + "_gzip"] > 0) or mode == "initial"
            )
    pages = {}
    for k, columns in [
        ("sku", ("changed",)),
        ("promotion", ("headers",)),
        ("links", ("headers", "members")),
    ]:
        sizes = [sum(m[i] for i in columns) for m in maps]
        pages[k] = {
            "pages": sum(max(1, (n + 99) // 100) for n in sizes),
            "peak": max(sizes, default=0),
            "overflow": sum(n > 100 for n in sizes),
        }
    wins = {}
    for a, b in [("sku", "links"), ("promotion", "links"), ("full", "runs")]:
        diff = [m[a + "_gzip"] - m[b + "_gzip"] for m in maps]
        wins[a] = {
            "smaller": sum(v > 0 for v in diff),
            "larger": sum(v < 0 for v in diff),
            "equal": diff.count(0),
        }
    return {
        "windows": len(maps),
        "initial": sum(m["initial_raw"] > 0 for m in maps),
        "pages": pages,
        "totals": totals,
        "wins": wins,
    }


def gather():
    manifest = w.h.verify(json.loads(w.h.OUT.read_bytes(), object_pairs_hook=unique))[
        "sellers"
    ]
    results = {}
    for seller in w.h.SELLERS:
        files = manifest[seller]["files"]
        chosen = {}
        for v in w.h.VERSIONS:
            name = f"{seller}-{v}.csv"
            require(w.digest(w.h.FOLDER / name) == files[name]["sha256"])
            chosen[files[name]["day"]] = name
        previous = last = None
        active = set()
        windows = {}
        for stamp, name in sorted(chosen.items()):
            day, states = snapshot(w.h.FOLDER / name, files[name])
            if previous is not None and (day - last).days == 1:
                common = states.keys() & previous.keys()
                windows[stamp] = sorted(
                    compare(
                        previous[k], states[k], [*k, str(last), stamp], k not in active
                    )
                    for k in common
                )
                active = common
            else:
                active = set()
            previous, last = states, day
            print(seller, stamp, flush=True)
        results[seller] = {"windows": windows, "summary": summarize(flat(windows))}
    all_rows = [r for seller in results.values() for r in flat(seller["windows"])]
    return {
        "fields": list(FIELDS),
        "sources": sources(),
        "sellers": results,
        "license": "CC BY-NC-SA 3.0 IGO",
        "summary": summarize(all_rows),
    }


def check(data):
    baseline = w.load()
    require(
        data["sources"] == sources()
        and data["license"] == baseline["license"]
        and data["fields"] == list(FIELDS)
    )
    require(set(data["sellers"]) == set(baseline["sellers"]))
    all_rows = []
    for seller, d in data["sellers"].items():
        prior = baseline["sellers"][seller]["windows"]
        require(d["windows"].keys() == prior.keys())
        for stamp, rows in d["windows"].items():
            require(rows == sorted(rows))
            require(
                sorted([w.sizes(e)[3], e[5]] for e in prior[stamp])
                == [r[:2] for r in rows]
            )
        records = flat(d["windows"])
        require(d["summary"] == summarize(records))
        all_rows.extend(records)
    require(data["summary"] == summarize(all_rows))
    total = data["summary"]["totals"]
    require(total["changed"] == baseline["combined"]["change"]["total"])
    require(total["new_link"] == baseline["combined"]["new_link"]["total"])
    require(
        data["summary"]["pages"]["sku"]["pages"]
        == baseline["combined"]["change"]["pages"]
    )
    return data


def load():
    require(w.digest(OUT) == PIN)
    return check(json.loads(OUT.read_bytes(), object_pairs_hook=unique))


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--replay", action="store_true")
    data = load()
    if args.parse_args().replay:
        require(check(gather()) == data)
    print(json.dumps(data["summary"], indent=2))


if __name__ == "__main__":
    main()

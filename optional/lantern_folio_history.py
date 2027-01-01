"""Stress one version change between list requests on pinned merchant archives."""

import argparse
import json
import re
from collections import Counter, defaultdict
from itertools import groupby
from pathlib import Path

from . import lantern_rollcall_panel as panel

chime = panel.chime
archive = chime.archive
OUT = archive.OUT.with_name("lantern-folio-history.json")
PLAN = archive.PLAN.with_name("lantern-folio-history-plan.ko.md")
OVERLAP = PLAN.with_name("lantern-folio-history-overlap-plan.ko.md")
PIN = "cb7b1e855b2fb0dc61366ada357023605c37e0852299677f4e20963079e6456e"
SHIFT_PIN = "9a6a0a4f52e79ba3cb35b02df883d611bc1cef68ae2f7d2ce67197ba54bb54d6"
SETS = {
    "city_oct": ("citymarketshops", range(675, 697)),
    "city_dec": ("citymarketshops", range(749, 763)),
    "bareket_dec": ("bareket", range(749, 763)),
}


def require(ok):
    if not ok:
        raise ValueError("Inconsistent promotion list evidence")


def provenance():
    require(chime.digest(archive.OUT) == SHIFT_PIN)
    october = {
        v: (day, sha, size, rows, valid)
        for v, day, sha, size, rows, valid, _ in panel.verify()["files"]
    }
    prior = json.loads(archive.OUT.read_bytes())["sellers"]
    result = {}
    for name, (seller, versions) in SETS.items():
        sources = []
        for v in versions:
            if name == "city_oct":
                day, sha, size, rows, valid = october[v]
                directory = "rollcall-history" if v in panel.EXTRA else "chime-history"
            else:
                info = prior[seller]["files"][f"{seller}-{v}.csv"]
                day, sha, size, rows, valid = (
                    info["day"],
                    info["sha256"],
                    info["bytes"],
                    sum(info["days"].values()),
                    info["valid"],
                )
                directory = "shift-history"
            sources.append((v, directory, day, sha, size, rows, valid))
        result[name] = sources
    return result


def encode(symbols):
    return "".join(str(len(list(g))) + code for code, g in groupby(symbols))


def decode(data):
    chunks = re.findall(r"([1-9][0-9]{0,4})([ABCD])", data)
    require(chunks and sum(int(n) for n, _ in chunks) <= 100000)
    raw = "".join(code * int(n) for n, code in chunks)
    require(encode(raw) == data)
    return raw


def traces(old, new):
    # A old-only, B new-only, C identical live terms, D changed terms on same identity.
    stores = defaultdict(list)
    for key in sorted(old.keys() | new.keys()):
        symbol = (
            "A"
            if key not in new
            else "B"
            if key not in old
            else "C"
            if old[key] == new[key]
            else "D"
        )
        stores[key[:2]].append(symbol)
    return [encode(t) for t in stores.values()]


def reconstruct(root):
    groups = {}
    for name, sources in provenance().items():
        seller, _ = SETS[name]
        series = []
        prior = None
        for v, directory, day, sha, size, rows, valid in sources:
            path = root / directory / f"{seller}-{v}.csv"
            require(path.stat().st_size == size)
            when, observed, rec = archive.read(path)
            require(
                [
                    str(when),
                    rec["sha256"],
                    rec["bytes"],
                    sum(rec["days"].values()),
                    len(observed),
                ]
                == [day, sha, size, rows, valid]
            )
            active = {k: o for k, o in observed.items() if o.start <= when < o.end}
            if prior is not None:
                series.append([v - 1, v, traces(prior, active)])
            prior = active
        groups[name] = series
    return {
        "source": [panel.PIN, SHIFT_PIN],
        "plan": chime.digest(PLAN),
        "overlap": chime.digest(OVERLAP),
        "series": groups,
    }


RULES = ("offset", "repair", "restart", "cursor", "pinned", "fixed_ids")
GUARDS = ("offset", "restart", "backfill")


def limited(events, cap):
    if cap is None:
        return events
    if len(events) - max(events.count("A"), events.count("B")) < cap:
        return ""
    old = new = 0
    out = []
    for state in events:
        a = old < cap and state != "B"
        b = new < cap and state != "A"
        if a or b:
            out.append(state if a and b else "A" if a else "B")
        old += a
        new += b
    require(old == new == cap)
    return "".join(out)


def boundaries(events, q, overlap=0):
    """Policy outputs count requests, missed stable and new keys, and observed departed keys."""
    require(0 <= overlap < q)
    # Each symbol is an identity in the union, in immutable order.
    old = "".join(events.split("B"))
    new = "".join(events.split("A"))
    n0, n1 = len(old), len(new)
    stride = q - overlap
    p0 = max(1, (n0 - overlap + stride - 1) // stride)
    p1 = max(1, (n1 - overlap + stride - 1) // stride)
    if overlap:
        left = [i for i, ch in enumerate(events) if ch != "B"]
        right = [i for i, ch in enumerate(events) if ch != "A"]
    targets = old.count("C")
    adds = new.count("B")
    dropped = old.count("A")
    changed = n0 != n1
    b = 0
    j = 0
    for state in events:
        if state != "A":
            j += 1
        if state == "B":
            continue
        b += 1
        if b < q or (b - q) % stride or b == n0:
            continue
        # New rank j includes all keys through the last old prefix key.
        # An identity retained by both versions can only be skipped in [j,b).
        offset = b - overlap
        p = offset // stride
        reads = p + max(1, p1 - p)
        cursor = p + max(1, (n1 - j + q - 1) // q)
        removed = old.count("A", 0, b)
        copies = new.count("C", offset, j) + new.count("D", offset, j)

        def losses(start, j=j, removed=removed):
            return (new.count("C", j, start), new.count("B", 0, start), removed)

        base = (reads, *losses(offset))
        if overlap:
            mismatch = left[offset:b] != right[offset:b]
            # Step backward when the new suffix starts beyond the prior final key.
            begin = offset
            extra = 0
            while begin > 0 and (begin >= n1 or right[begin] > left[b - 1]):
                begin = max(0, begin - q)
                extra += 1
            yield {
                "stable": targets,
                "new": adds,
                "mismatch": mismatch,
                "rules": {
                    "offset": base,
                    "restart": (p + 1 + p1, 0, 0, 0) if mismatch else base,
                    "backfill": (reads + extra, *losses(begin)),
                },
            }
            continue
        yield {
            "after": p,
            "stable": targets,
            "new": adds,
            "same_pages": p0 == p1,
            "same_total": not changed,
            "duplicates": copies,
            "rules": {
                "offset": base,
                "repair": (reads + 1, *losses(b - q)) if changed else base,
                "restart": (p + 1 + max(1, p1), 0, 0, 0) if changed else base,
                "cursor": (cursor, *losses(j)),
                "pinned": (p0, 0, adds, dropped),
                "fixed_ids": (p0, 0, adds, removed),
            },
        }


def summarize(scans):
    totals = Counter()
    scores = {k: Counter() for k in RULES}
    worst = None
    hidden = None
    affected = set()
    pairs = set()
    for v, scope, scan in scans:
        pairs.add(v)
        n = scan["stable"]
        adds = scan["new"]
        dup = scan["duplicates"]
        gap = scan["rules"]["offset"][1]
        require(not (dup and gap))
        totals["boundaries"] += 1
        totals["stable"] += n
        totals["new"] += adds
        totals["duplicates"] += dup
        totals["duplicated_boundaries"] += int(dup > 0)
        totals["same_total"] += int(scan["same_total"])
        totals["same_pages"] += int(scan["same_pages"])
        silent = scan["same_total"] and not dup
        totals["same_unique"] += int(silent)
        totals["same_unique_stable"] += silent * n
        totals["page_count_blind"] += int(scan["same_pages"] and gap > 0)
        totals["header_blind"] += int(silent and gap > 0)
        totals["header_blind_lost"] += silent * gap
        if gap:
            affected.add(v)
            case = [v, scope, scan["after"], gap, n]
            if worst is None or gap > worst[3]:
                worst = case
            if silent and (hidden is None or gap > hidden[3]):
                hidden = case
        for k, (reads, miss, unknown, removed) in scan["rules"].items():
            require(0 <= miss <= gap <= n and reads >= 1 and 0 <= unknown <= adds)
            m = scores[k]
            m["requests"] += reads
            m["omissions"] += miss
            m["affected"] += int(miss > 0)
            m["unseen_new"] += unknown
            m["departed_keys"] += removed
    totals["pairs"] = len(pairs)
    totals["pairs_with_loss"] = len(affected)
    return {"totals": totals, "rules": scores, "max": worst, "max_hidden": hidden}


def overlap_report(scans):
    scores = {k: Counter() for k in GUARDS}
    totals = Counter()
    for scan in scans:
        for k in ("stable", "new", "mismatch"):
            totals[k] += scan[k]
        totals["boundaries"] += 1
        for k, (reads, miss, unknown, removed) in scan["rules"].items():
            require(not miss or k == "offset")
            m = scores[k]
            m["requests"] += reads
            m["omissions"] += miss
            m["affected"] += int(miss > 0)
            m["unseen_new"] += unknown
            m["departed_keys"] += removed
            m["extra"] += int(reads > scan["rules"]["offset"][0])
    return {"totals": totals, "rules": scores}


def collections(series, split, desc, q):
    for v, stores in series:
        for i, t in enumerate(stores if split else ["".join(stores)]):
            for s in boundaries(t[::-1] if desc else t, q):
                yield v, i, s


def experiments(series):
    for split in (False, True):
        for q in (100, 20):
            for desc in (False, True):
                yield (
                    ("branch" if split else "all", q, "desc" if desc else "asc"),
                    collections(series, split, desc, q),
                )
    yield (
        ("first500", 100, "asc"),
        (
            (v, 0, s)
            for v, stores in series
            for s in boundaries(limited("".join(stores), 500), 100)
        ),
    )


def evaluate(raw):
    require(raw["overlap"] == chime.digest(OVERLAP))
    require(
        raw["source"] == [panel.PIN, SHIFT_PIN] and raw["plan"] == chime.digest(PLAN)
    )
    require(set(raw["series"]) == set(SETS))
    reports = {}
    for name, sources in provenance().items():
        series = []
        expected = sources[0][-1]
        prior = None
        for (v, w, segments), source in zip(
            raw["series"][name], sources[1:], strict=True
        ):
            require(v + 1 == w == source[0] and segments)
            stores = [decode(s) for s in segments]
            merged = "".join(stores)
            count = len(merged) - merged.count("B")
            newer = len(merged) - merged.count("A")
            require(0 < count <= expected and 0 < newer <= source[-1])
            require(prior is None or prior == count)
            prior = newer
            expected = source[-1]
            series.append((v, stores))
        reports[name] = {
            "_".join(map(str, config)): summarize(rows)
            for config, rows in experiments(series)
        }
        for scope in ("all", "branch"):
            for overlap in (1, 20):
                reports[name][f"{scope}_overlap_{overlap}"] = overlap_report(
                    s
                    for _, stores in series
                    for t in (stores if scope == "branch" else ["".join(stores)])
                    for s in boundaries(t, 100, overlap)
                )
    return reports


def package(raw):
    return raw | {"metrics": evaluate(raw)}


def verify():
    require(chime.digest(OUT) == PIN)
    raw = json.loads(OUT.read_bytes())
    saved = raw.pop("metrics")
    calculated = evaluate(raw)
    require(
        saved == calculated
        and chime.canonical(raw | {"metrics": calculated}) == OUT.read_bytes()
    )
    return raw | {"metrics": calculated}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path)
    options = parser.parse_args()
    doc = verify()
    if options.replay:
        require(package(reconstruct(options.replay)) == doc)
    for key, metrics in doc["metrics"].items():
        s = metrics["all_100_asc"]
        print(
            key,
            s["totals"]["boundaries"],
            "switches",
            s["rules"]["offset"]["omissions"],
            "missed",
        )

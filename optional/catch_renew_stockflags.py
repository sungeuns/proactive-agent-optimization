"""Offline replay of disagreement between two observed availability fields."""

import argparse
import json
from collections import Counter

from . import catch_renew_deeper as d

check, encode, sha = d.check, d.encode, d.sha
OUT = d.out.with_name("catch-renew-stockflags.json")
PLAN = d.plan.with_name("catch-renew-stockflags-plan.ko.md")
PIN = "d1cb319d3e5c5ec535574a56973d7eea83056f307357aab40d34f853507c2b83"
FIRST_PLAN = "e918128750b7dc83a63441fed50ec1f22c389f8981ec6fd8c3136136ff11807e"
RESULT = "aad19eb6a7f857db27cdfebefcf30b4db3cc03f226f104b42e410eb180a579f6"
FIRST_RESULT = "bb5f6cb97d2a75c1b5cbd0dcd513dcd44bb70e70cbde9d903fe9e9f352158cbc"
SHOPS = (1002, 1004, 1008, 1009)
CLASSES = ("neither", "available", "stock", "both", "missing")
PROXIES = {"both": 3, "stock": 2, "available": 1}
ARMS = ("price", "stock", "available", "both", "continuous", "next", "legacy")
SETS = ("standard", "complete", "price_normal", "price_complete")
NEXT = (
    "same",
    "changed",
    "absent",
    "no_price",
    "stock",
    "available",
    "neither",
    "missing",
    "end",
)
FIELDS = (
    "issued",
    "hit",
    "miss",
    "early",
    "after",
    "unseen",
    "unseen_closed",
    "late",
    "changed",
    "gap",
)
EMPTY = (0, 4, 0, 0)


def signals(row):
    info = row.get("inStoreAvailabilityInfo")
    state = info.get("status") if isinstance(info, dict) else None
    yes = row.get("isAvailable")
    missing = type(yes) is not bool or not isinstance(state, str) or not state
    if info is None and yes is True:
        return 13  # Missing stock object permitted by the prior parser.
    return (4 if missing else 0) | (2 if state == "IN_STOCK" else 0) | int(yes is True)


def observed(row):
    """First value is a signed *eligible* amount. Last value is any posted amount."""
    mask = signals(row)
    p, ts = row["price"], row["timestamp"]
    check(type(ts) is int and ts > 0)
    if type(p) is not int or p <= 0:
        return 0, mask, ts, 0
    # Reuse the price parser without prefiltering the very signals under study.
    kind = d.week.m.e.classify(
        {**row, "isAvailable": True, "inStoreAvailabilityInfo": None}
    )
    value = p if kind == "discount" else -p if kind == "normal" else 0
    return value, mask, ts, p


def parse(lines, cut):
    batches = {shop: {} for shop in SHOPS}
    for i, line in enumerate(lines):
        row = json.loads(line)
        shop = row["store"]
        if shop not in batches:
            continue
        k = row["productId"]
        batch = batches[shop]
        batch[k] = None if k in batch or (shop != 1002 and i < cut) else observed(row)
    return {
        s: {k: v for k, v in b.items() if v is not None} for s, b in batches.items()
    }


def load(record, meta):
    from compression import zstd

    part = (d.week.m.e.DATA / record["file"]).read_bytes()
    suffix = (d.root / meta["file"]).read_bytes()
    check(len(part) == 524288 and len(suffix) == 1048576)
    check(sha(part) == record["sha256"] and sha(suffix) == meta["sha256"])
    check(meta["day"] == record["day"] and meta["file"] == record["file"] + "2")

    def lines(blob):
        r = zstd.ZstdDecompressor().decompress(blob, max_length=96 * 1024**2)
        check(len(r) < 96 * 1024**2)
        return r.split(b"\n")[:-1]

    cut = len(lines(part))
    rows = lines(part + suffix)
    check(len(rows) == meta["rows"] and cut == meta["cut"])
    batches = parse(rows, cut)
    for s, b in batches.items():
        check(
            sum(1 for v, m, *_ in b.values() if v and m in (3, 13))
            == meta["usable"][str(s)]
        )
    return batches


def lag(hist):
    n = sum(hist.values())
    if not n:
        return {"n": 0, "min": None, "median": None, "max": None}
    total = 0
    for sec in sorted(hist):
        total += hist[sec]
        if 2 * total >= n:
            break
    return {"n": n, "min": min(hist), "median": sec, "max": max(hist)}


def raw():
    return {
        "rows": 0,
        "no_price": 0,
        "priced": {name: {"n": 0, "normal": 0, "discount": 0} for name in CLASSES},
        "follow": {
            name: {**dict.fromkeys(NEXT, 0), "seconds": Counter()}
            for name in ("stock", "available")
        },
    }


def follow(stats, prev, batch):
    for k, (mask, t, p) in prev.items():
        row = stats["follow"][CLASSES[mask]]
        if batch is None:
            key = "end"
        elif k not in batch:
            key = "absent"
        else:
            _, m, u, q = batch[k]
            check(u > t)
            row["seconds"][u - t] += 1
            if not q:
                key = "no_price"
            elif m == 3:
                key = "same" if p == q else "changed"
            else:
                key = CLASSES[min(m, 4)]
        row[key] += 1


def ingest(stats, batch):
    stats["rows"] += len(batch)
    conflict = {}
    for k, (v, m, t, p) in batch.items():
        if not p:
            stats["no_price"] += 1
            continue
        row = stats["priced"][CLASSES[min(m, 4)]]
        row["n"] += 1
        if v:
            row["discount" if v > 0 else "normal"] += 1
        if m in (1, 2):
            conflict[k] = m, t, p
    return conflict


def blank():
    return {
        "items": 0,
        "events": 0,
        "closed": 0,
        "proxies": {
            name: {
                "target": 0,
                "final": 0,
                "arms": {
                    a: {
                        **dict.fromkeys(FIELDS, 0),
                        "before_s": Counter(),
                        "later_s": Counter(),
                    }
                    for a in ARMS
                },
            }
            for name in PROXIES
        },
    }


def episodes(path, price_normal):
    """Newest qualifying normal anchors a single price episode."""
    proof = 0
    valid = []
    for t in range(1, 11):
        v, m, *_ = path[t]
        if v < 0 and (price_normal or m == 3):
            if valid:
                yield proof, valid, True
            proof, valid = t, []
        elif proof and 0 < v < -path[proof][0]:
            valid.append(t)
    if valid:
        yield proof, valid, False


def grade(path, price_normal, *groups):
    check(len(path) == 11 and path[0][0] > 0 and path[0][1] == 3)
    for group in groups:
        group["items"] += 1
    for witness, valid, closed in episodes(path, price_normal):
        first = valid[0]
        picks = {
            name: next((t for t in valid if path[t][1] & mask == mask), 0)
            for name, mask in PROXIES.items()
        }
        dual = picks["both"]
        clean = dual and all(
            path[t][0] and path[t][1] == 3 for t in range(witness, dual + 1)
        )
        picks.update(
            price=first,
            legacy=next((u for u in valid if path[u][1] in (3, 13)), 0),
            continuous=dual if clean else 0,
            next=dual if dual <= first + 1 else 0,
        )
        for group in groups:
            group["events"] += 1
            group["closed"] += int(closed)
            for name, mask in PROXIES.items():
                ref = picks[name]
                proxy = group["proxies"][name]
                proxy["target"] += int(bool(ref))
                proxy["final"] += int(10 in valid and path[10][1] & mask == mask)
                for arm, t in picks.items():
                    r = proxy["arms"][arm]
                    hit = bool(t and path[t][1] & mask == mask)
                    r["miss"] += int(ref > 0 and not hit)
                    if not t:
                        continue
                    r["issued"] += 1
                    if hit:
                        r["hit"] += 1
                    elif not ref:
                        r["unseen"] += 1
                        r["unseen_closed"] += int(closed)
                    elif t < ref:
                        r["early"] += 1
                    else:
                        r["after"] += 1
                    if ref and t != ref:
                        delta = path[t][2] - path[ref][2]
                        check((t - ref) * delta > 0)
                        if hit:
                            r["late"] += 1
                        r["later_s" if t > ref else "before_s"][abs(delta)] += 1
                        r["changed"] += int(path[t][0] != path[ref][0])
                        r["gap"] += int(
                            any(
                                not path[u][0]
                                for u in range(min(t, ref) + 1, max(t, ref))
                            )
                        )


WAYS = {
    "both": (3,),
    "stock": (2, 3, 6),
    "available": (1, 3, 5, 13),
    "legacy": (3, 13),
    "price": tuple(range(14)),
}


def explore():
    return {
        "single": {
            rule: {"hit": 0, "extra": 0, "miss": 0, "seconds": Counter()}
            for rule in WAYS
        },
        "later": {
            flag: {
                "unique": 0,
                "end": 0,
                "same": 0,
                "changed": 0,
                "gap": 0,
                "seconds": Counter(),
            }
            for flag in ("stock", "available")
        },
    }


def endpoint(rows, path):
    p, signal, *_ = path[10]
    if p <= 0:
        return
    picks = {}
    for rule, masks in WAYS.items():
        t = next(
            (u for u in range(9, 0, -1) if path[u][0] < 0 and path[u][1] in masks), 0
        )
        picks[rule] = t if signal in masks and t and p < -path[t][0] else 0
    ref = picks["both"]
    for name, t in picks.items():
        row = rows[name]
        if t and ref:
            row["hit"] += 1
            if t != ref:
                check(t > ref)
                row["seconds"][path[t][2] - path[ref][2]] += 1
        elif t:
            row["extra"] += 1
        elif ref:
            row["miss"] += 1


def track(rows, seen, batch, conflict, final):
    for k, (m, t, p) in conflict.items():
        if (k, m) not in seen:
            row = rows[CLASSES[m]]
            row["unique"] += 1
            row["end"] += int(final)
            seen[k, m] = (t, p, False)
    for (k, m), entry in seen.items():
        if not entry:
            continue
        t, p, gap = entry
        _, flags, stamp, price = batch.get(k, EMPTY)
        if not price:
            seen[k, m] = t, p, True
        elif flags == 3:
            row = rows[CLASSES[m]]
            row["same" if p == price else "changed"] += 1
            row["seconds"][stamp - t] += 1
            row["gap"] += int(gap)
            seen[k, m] = None


def window(sample, batches, start):
    prior = sample["prior"]
    original = {k: v for k, v in batches[0].items() if v[1] in (3, 13)}
    old, t = d.week.baskets.groups(start, original)
    prior["tail"] += t
    prior["items"] += 16 * len(old)
    for bundle in old:
        for key in bundle:
            current = [p.get(key, EMPTY) for p in batches]
            r = d.week.item([q if m in (3, 13) else 0 for q, m, *_ in current])
            prior["events"] += len(r.valid)
            prior["final"] += int(bool(r.proof[-1]))
    base = {k: v for k, v in batches[0].items() if v[1] == 3}
    groups, tail = d.week.baskets.groups(start, base)
    sample["tail"] += tail
    scores = sample["scores"]
    for group in groups:
        for k in group:
            path = [s.get(k, EMPTY) for s in batches]
            endpoint(sample["explore"]["single"], path)
            complete = all(r[0] for r in path)
            grade(
                path,
                False,
                *(
                    [scores["standard"], scores["complete"]]
                    if complete
                    else [scores["standard"]]
                ),
            )
            grade(
                path,
                True,
                *(
                    [scores["price_normal"], scores["price_complete"]]
                    if complete
                    else [scores["price_normal"]]
                ),
            )


def replay():
    check(sha(PLAN.read_bytes()) == PIN)
    data = d.verify()
    records = d.week.m.inputs()["wool22"][1]
    result = {
        str(shop): {
            "raw": raw(),
            "explore": explore(),
            "prior": dict.fromkeys(("tail", "items", "events", "final"), 0),
            "tail": 0,
            "scores": {k: blank() for k in SETS},
        }
        for shop in SHOPS
    }
    seen = {s: {} for s in SHOPS}
    prev = {s: {} for s in SHOPS}
    rolling = {s: [] for s in SHOPS}
    for index, (r, meta) in enumerate(zip(records, data["inputs"], strict=True)):
        rows = load(r, meta)
        for shop, batch in rows.items():
            sample = result[str(shop)]
            stats = sample["raw"]
            follow(stats, prev[shop], batch)
            prev[shop] = ingest(stats, batch)
            track(
                sample["explore"]["later"], seen[shop], batch, prev[shop], index == 21
            )
            queue = rolling[shop]
            queue.append({k: v for k, v in batch.items() if v[0]})
            if index >= 10:
                window(sample, queue, index - 10)
                queue.pop(0)
        del rows, batch
    for shop in SHOPS:
        sample = result[str(shop)]
        follow(sample["raw"], prev[shop], None)
        for rows in sample["explore"].values():
            for row in rows.values():
                row["seconds"] = lag(row["seconds"])
        for entry in sample["raw"]["follow"].values():
            entry["seconds"] = lag(entry["seconds"])
        for group in sample["scores"].values():
            for proxy in group["proxies"].values():
                for arm in proxy["arms"].values():
                    for kind in ("before_s", "later_s"):
                        arm[kind] = lag(arm[kind])
    return {"plan": PIN, "deeper": d.RESULT, "samples": result}


def audit_lag(row, n):
    check(row["n"] == n)
    if n:
        check(0 < row["min"] <= row["median"] <= row["max"])
    else:
        check(row == lag({}))


def audit(group):
    check(0 <= group["closed"] <= group["events"] <= 5 * group["items"])
    check(set(group["proxies"]) == set(PROXIES))
    for key, proxy in group["proxies"].items():
        target = proxy["target"]
        checks = proxy["arms"]
        check(0 <= proxy["final"] <= target <= group["events"])
        check(set(checks) == set(ARMS))
        check(checks[key]["hit"] == checks[key]["issued"] == target)
        check(checks["price"]["issued"] == group["events"])
        check(
            checks["both"]["issued"]
            <= min(checks["stock"]["issued"], checks["available"]["issued"])
        )
        for name, r in checks.items():
            check(all(type(r[k]) is int and r[k] >= 0 for k in FIELDS))
            check(r["issued"] == r["hit"] + r["early"] + r["after"] + r["unseen"])
            check(r["hit"] + r["miss"] == target)
            check(r["unseen_closed"] <= min(group["closed"], r["unseen"]))
            check(r["unseen"] <= group["events"] - target)
            check(r["issued"] - r["unseen"] <= target)
            check(r["late"] <= r["hit"])
            check(max(r["changed"], r["gap"]) <= r["early"] + r["after"] + r["late"])
            audit_lag(r["before_s"], r["early"])
            audit_lag(r["later_s"], r["late"] + r["after"])
            check(r["issued"] == group["proxies"]["both"]["arms"][name]["issued"])
            if name in ("both", "continuous", "next"):
                check(r["issued"] == r["hit"])
            if name == "price" or (key == "both" and name in ("stock", "available")):
                check(not r["after"] and not r["late"])


def validate(doc):
    check(
        sha(PLAN.read_bytes()) == PIN
        and doc["plan"] == PIN
        and doc["deeper"] == d.RESULT
    )
    prior = {
        "plan": FIRST_PLAN,
        "deeper": d.RESULT,
        "samples": {
            k: {a: b for a, b in v.items() if a != "explore"}
            for k, v in doc["samples"].items()
        },
    }
    check(sha(encode(prior)) == FIRST_RESULT)
    base = d.verify()["samples"]
    refs = {k: v["counts"] for k, v in base.items()}
    refs["1002"] = d.week.verify()["samples"]["wool22"]["counts"]
    check(set(doc["samples"]) == set(refs) == set(map(str, SHOPS)))
    for key, sample in doc["samples"].items():
        ref = refs[key]
        raw = sample["raw"]
        priced = raw["priced"]
        check(set(priced) == set(CLASSES))
        check(raw["rows"] == sum(row["n"] for row in priced.values()) + raw["no_price"])
        for row in priced.values():
            check(0 <= row["normal"] + row["discount"] <= row["n"])
        check(set(raw["follow"]) == {"stock", "available"})
        for flag, row in raw["follow"].items():
            check(sum(row[k] for k in NEXT) == priced[flag]["n"])
            audit_lag(row["seconds"], priced[flag]["n"] - row["end"] - row["absent"])
        scores = sample["scores"]
        check(set(scores) == set(SETS))
        std = scores["standard"]
        check(
            sample["prior"]
            == {
                "tail": ref["tail"],
                "items": 16 * ref["lists"],
                "events": ref["events"],
                "final": ref["final"],
            }
        )
        check(std["items"] <= 16 * ref["lists"] and std["items"] % 16 == 0)
        exp = sample["explore"]
        check(
            set(exp["single"]) == set(WAYS)
            and set(exp["later"]) == {"stock", "available"}
        )
        for rule, row in exp["single"].items():
            check(row["hit"] + row["miss"] == std["proxies"]["both"]["final"])
            check(row["hit"] + row["extra"] <= std["items"])
            check(row["seconds"]["n"] <= row["hit"])
            audit_lag(row["seconds"], row["seconds"]["n"])
            if rule == "both":
                check(row["extra"] == row["miss"] == row["seconds"]["n"] == 0)
        for flag, row in exp["later"].items():
            count = row["same"] + row["changed"]
            check(
                0
                <= row["gap"]
                <= count
                <= row["unique"] - row["end"]
                <= priced[flag]["n"]
            )
            audit_lag(row["seconds"], count)
        check(0 <= sample["tail"] <= 180)
        for group in scores.values():
            audit(group)
        check(std["items"] == scores["price_normal"]["items"])
        check(
            scores["complete"]["items"]
            == scores["price_complete"]["items"]
            <= std["items"]
        )
        for main, sub in (("standard", "complete"), ("price_normal", "price_complete")):
            check(scores[sub]["events"] <= scores[main]["events"])
            for p in PROXIES:
                large = scores[main]["proxies"][p]
                small = scores[sub]["proxies"][p]
                check(small["target"] <= large["target"])
                for arm in ARMS:
                    a, b = small["arms"][arm], large["arms"][arm]
                    check(not a["gap"] and all(a[k] <= b[k] for k in FIELDS))
    return doc


def verify():
    data = OUT.read_bytes()
    doc = json.loads(data)
    check(sha(data) == RESULT and encode(doc) == data)
    return validate(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    doc = verify()
    if parser.parse_args().replay:
        check(encode(replay()) == encode(doc))
    for key, sample in doc["samples"].items():
        proxy = sample["scores"]["standard"]["proxies"]["both"]
        print(
            key,
            proxy["target"],
            {k: (v["hit"], v["early"], v["unseen"]) for k, v in proxy["arms"].items()},
        )

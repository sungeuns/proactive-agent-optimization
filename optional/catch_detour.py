"""Audit the matched shop, connection logs, checkout and pixel evidence offline."""

import json
from collections import Counter
from statistics import median

from tools.sale_times import unique

from . import catch_detour_run as run
from . import catch_signal as signal
from . import catch_signal_audit as ref
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

INPUTS = "56c2267a9a0000e2fff6da295eacef748b90ccde3e48ff511f6dc4e512652389"
PIN = "87d0f8ebc6156f6889d6736ccd72567fa513745ab2f8af8f45358a9fbc3d4c53"
ARMS = run.ARMS


def read():
    raw = run.FILE.read_bytes()
    need(digest(raw) == PIN)
    doc = json.loads(raw, object_pairs_hook=unique)
    need(canonical(doc) == raw)
    return doc


def edits(w, ids):
    anchor = w["anchor"]
    case = w["case"]
    changes = w["saves"]
    need(len(changes) == 3)
    prices = ref.ITEM if w["kind"] == "item" else ref.FEE
    for i, (save, pair) in enumerate(
        zip(
            changes,
            (ref.LOW, ref.LOW if case == "flat" else prices, ref.LOW),
            strict=True,
        )
    ):
        start = anchor + 2000 * i
        keep = i > 0 and w["kind"] == "fee"
        need(save["keep"] is keep)
        ref.clock(
            start + 15,
            save["start"],
            save["saved"],
            save["prepared"],
            save["posted"],
            start + 999,
        )
        need(save["saved"] // 1000 == save["observed"] == start // 1000)
        if keep:
            need(save["sale"] == changes[0]["sale"])
            # The original sale window survives a fee-only change. Check
            # the original start against the first edit, the cart against this one.
            ref.sources(save | {"start": changes[0]["start"]}, ids, *pair)
        else:
            ref.sources(save, ids, *pair)
    down, up = w["down"], w["up"]
    if case == "normal":
        need(down is up is None)
    else:
        ref.clock(anchor + 3900, down, changes[-1]["start"], up)
        need(2000 <= up - down < 2100)
    return [run.commerce.point(r) for r in changes]


def validate_body(p, mode, rows, product):
    raw = p["body"].encode()
    parsed = run.reader.decode(raw, mode, ref.SKU, p["end"])
    exact(parsed, rows)
    if mode == "api":
        data = json.loads(raw)
        need(data["id"] == product["id"] and data["sku"] == ref.SKU)
        exact(
            data["extensions"][run.reader.KEY],
            {"v": 1, "scope": run.reader.SCOPE, "sku": ref.SKU, "rows": rows},
        )
    elif mode == "html":
        need(p["body"] == product["html"] + run.reader.table(ref.SKU, rows))
    else:
        exact(
            json.loads(raw),
            {"v": 1, "scope": run.reader.SCOPE, "sku": ref.SKU, "rows": rows},
        )


def checkout(s, points, frame):
    need(len(points) == 3)
    saved, sale, unit, fee = points[-1]
    journal = run.journal(points)
    meta = {
        "saved": saved,
        "sale": sale,
        "unit": unit,
        "fee": fee,
        "total": unit + fee,
        "sha256": digest(journal),
        "bytes": len(journal),
        "end": saved // 1000,
    }
    record = {
        k: v for k, v in s.items() if k not in ("slot", "probes", "checked", "sha256")
    }
    record.update(
        received=s["checked"], digest=s["sha256"], rev=len(points), end=saved // 1000
    )
    if ref.checkout(record, meta):
        ((start, identifier, end),) = frame["sends"]
        ref.clock(s["quote"]["issued_ms"], start, end, s["done"])
        need(identifier == s["id"])
        return 1
    return 0


def check_lane(w, arm, points, frame, delta):
    case = w["case"]
    anchor = w["anchor"]
    target = anchor + 4000
    low = w["saves"][-1]
    watch = w["watches"][arm]
    log = watch["log"]
    stats = Counter()
    seen = case == "seen"
    backup = arm != "primary"
    allowed = arm.split("-")[0]
    n = 2 if seen else 1
    need(log[0]["slot"] == anchor + 720)
    if seen:
        need(log[1]["slot"] == anchor + 2850)
    if case == "withdraw":
        need(len(log) == 1 and watch["state"] == "withdrawn")
        ref.clock(log[0]["done"], target - 460, watch["at"], target)
    else:
        need(watch["state"] == "finished" and len(log) > n)
        need(log[n]["slot"] == target + w["offset"])
    prev = 0
    recognized = []
    screens = 0
    reads = Counter()
    confirms = Counter()
    last = 0
    for i, s in enumerate(log):
        need(s["slot"] > last)
        last = s["slot"]
        if i > n:
            need(last >= log[i - 1]["slot"] + 300)
        probes = s["probes"]
        need(len(probes) in (1, 2) and probes[0]["mode"] == "feed")
        if len(probes) == 2:
            need(backup and "fail" in probes[0] and probes[1]["mode"] == allowed)
            need(case != "normal" and i >= n)
        for p in probes:
            mode = p["mode"]
            ref.clock(max(prev, last), p["at"], p["end"])
            prev = p["end"]
            stats["probes"] += 1
            stats["backup"] += mode != "feed"
            if "fail" in p:
                need("body" not in p)
                stats["fail"] += 1
                continue
            need(p is probes[-1])
            route = "main" if mode == "feed" else "backup"
            reads[route] += 1
            if case != "normal" and (mode == "feed" or case == "both"):
                need(p["at"] < w["down"] or p["end"] >= w["up"])
        if "fail" in probes[-1]:
            need(set(s) == {"slot", "probes"} and i >= n)
            continue
        p = probes[-1]
        stop = 1 if i == 0 else (2 if seen and i == 1 else 3)
        need(p["end"] >= w["saves"][stop - 1]["posted"])
        prior = stop - (2 if mode == "feed" or arm.endswith("-pair") else 1)
        rows = points[max(prior, 0) : stop]
        validate_body(p, mode, rows, w["saves"][stop - 1]["product"])
        recognized += [
            row for row in rows if not recognized or row[0] > recognized[-1][0]
        ]
        need(s["sha256"] == digest(run.journal(recognized)))
        ref.clock(p["end"], s["checked"], s["done"])
        prev = s["done"]
        status = s["watch"]["status"]
        if i >= n and not stats["arrived"]:
            stats["arrived"] = p["end"] - low["saved"]
        if status == "fetch":
            need(recognized == points and case not in ("flat", "withdraw"))
            stats["fetch"] += 1
            confirms[route] += int("evidence_at" in s) + int("ask" in s)
            if case == "cart":
                exact(s["basket"], {"status": "unavailable"})
                exact(s["quote"], ref.view("cart"))
                need(s["repeat"] == "cart")
                stats["unavailable"] += 1
            else:
                screens += checkout(s, points, frame)
        else:
            exact(s["watch"], ref.view(status))
            need(set(s) == {"slot", "probes", "checked", "done", "sha256", "watch"})
            need(status in ("too_late", "waiting", "spent", "cart", "late"))
            if status == "too_late":
                need(s["done"] >= low["observed"] * 1000 + 1370)
            if i < n:
                need(status == "waiting")
    need(stats["fetch"] <= 1 and screens == len(frame["sends"]) <= 1)
    for via in ["main", "backup"] if backup else ["main"]:
        d = delta[arm + "/" + via]
        need(d["check"] == confirms[via])
        need(d["revision"] == reads[via] + d["busy"])
        stats.update(
            {"tls": d["bytes"], "busy": d["busy"], "connections": d["connections"]}
        )
    score = run.display.grade(frame, low["saved"], low["sale"])
    score["samples"] = frame["samples"]
    if case not in run.ELIGIBLE:
        need(not score["shown"] and not screens)
    if score["timely"]:
        need(case in run.ELIGIBLE and screens == 1 and stats["fetch"] == 1)
    return {"score": score, **stats}


def wave(w, setup, previous, ids):
    exact([w[k] for k in ("case", "kind", "offset")], list(setup))
    points = edits(w, ids)
    frames = signal.expand(w["frames"])
    need(set(frames) == set(w["watches"]) == set(ARMS))
    delta = {}
    for k, counts in w["counters"].items():
        need(k in {a + "/main" for a in ARMS} | {a + "/backup" for a in ARMS[1:]})
        need(counts["open"] == counts["errors"] == counts["bad"] == 0)
        need(counts["bytes"] == counts["rx"] + counts["tx"])
        delta[k] = {f: v - previous.get(k, {}).get(f, 0) for f, v in counts.items()}
        need(all(type(v) is int and v >= 0 for v in delta[k].values()))
    need(len(delta) == 9)
    return {a: check_lane(w, a, points, frames[a], delta) for a in ARMS}


def audit(doc):
    exact(doc["sources"], run.sources())
    need(digest(canonical(doc["sources"])) == INPUTS)
    exact(doc["before"], doc["after"])
    need(not doc["before"]["orders"] and len(doc["waves"]) == 34)
    need(sorted(doc["templates"].values()) == ["blank", "exact", "wrong"])
    ids = ref.identities(doc["waves"][0]["saves"][0])
    out = []
    previous = {}
    stop = 0
    for w, case in zip(doc["waves"], run.CASES, strict=True):
        need(w["anchor"] > stop)
        stop = w["anchor"] + 9000
        out.append(wave(w, case, previous, ids))
        previous = w["counters"]
    return out


def summary(rows):
    result = {}
    for arm in ARMS:
        items = [row[arm] for row in rows]
        scores = [item["score"] for item in items]
        first = [s["first_ms"] for s in scores if s["timely"]]
        result[arm] = {
            k: sum(it.get(k, 0) for it in items)
            for k in (
                "tls",
                "busy",
                "connections",
                "probes",
                "backup",
                "fetch",
                "fail",
                "unavailable",
            )
        }
        result[arm].update(
            total=len(items),
            timely=len(first),
            median=median(first) if first else None,
            strict=sum(s["timely"] and not s["unknown"] for s in scores),
            wrong=sum(s["wrong"] for s in scores),
            duplicates=sum(s["runs"] > 1 for s in scores),
            unread=sum(s["unknown"] for s in scores),
            samples=sum(s["samples"] for s in scores),
            covered=sum(s["covered"] for s in scores),
            max_gap=max(s["gap_ms"] for s in scores),
        )
    return result


if __name__ == "__main__":
    rows = audit(read())
    print(json.dumps(summary(rows[:28]), sort_keys=True))
    print("negative controls", summary(rows[28:])["api-pair"]["unavailable"])

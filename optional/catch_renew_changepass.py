"""Offline cart, PHP, HTTP and desktop evidence for a public change record."""

import json
import sys
from collections import Counter, defaultdict
from itertools import product

from tools import offerwatch_renew_changepass as cp
from tools import offerwatch_renew_changepass_patch as delta

from . import catch_renew_changepass_capture as capture
from . import catch_renew_resume as prior
from . import catch_renew_wave as wave
from . import catch_renew_wave_cases as design
from .catch_renew_crossing_woo import check, digest, same, validate_install
from .catch_renew_wave import MS

PINS = {
    "first": "101d96ac48a3b9a8016beaa33d8ddeb94351339bc48a3b5f26f8d2ca3d0e1ac1",
    "repeat": "2004165311b91969c6cbe79cf601d7de579fe99cb048a843411a21a7fb361293",
}
OUT = capture.path("first").with_name("catch-renew-changepass.json")
SCENES = ("quiet", "few", "all", "gap", "lag", "blind")
METHODS = ("old", "cart", "full", "board", "bits", "patch")
FORMATS = ("html", "json")
KEYS = list(design.SKUS)
FACES = list(design.FACES)


def load(mode):
    raw = capture.path(mode).read_bytes()
    same(digest(raw), PINS[mode], "measurement")
    doc = json.loads(raw)
    same(doc["sources"], capture.sources(), "harness")
    same(doc["mode"], mode, "installation")
    return doc["shop"]


def prices(scene):
    return "plain" if scene == "quiet" else "risk"


def rows(scene, middle=False, blind=False):
    state = {}
    for k in KEYS:
        moved = middle and (scene == "all" or (scene != "quiet" and k == "OW-D"))
        changed = not middle and not blind and scene != "quiet"
        state[k] = [
            97000 if moved else wave.unit(k),
            4000,
            int(changed and k == "OW-F"),
            1,
            int(changed and k == "OW-C"),
        ]
    return state


def request(q, name, stats, meter, after):
    check(after <= q["start"] < q["end"], "ordered HTTP")
    meter.update(bodyBytes=q["trace"][0][5], elapsedUs=(q["end"] - q["start"]) // 1000)
    return prior.request(q, stats, name, [], meter)


def observe(q, policy, seq, scene, stats, meter, after):
    obj = request(q, policy, stats, meter, after)
    same(obj, {"scope": "cp-" + scene, "seq": seq, "at": obj["at"]}, "publication")
    check(
        type(obj["at"]) is int and q["start"] // MS <= obj["at"] <= q["end"] // MS,
        "observed",
    )
    return obj


def mask(scene, head):
    # 64 bits, ordered by seller key: C and F change; D moves away and back.
    m = {"quiet": 0, "all": (1 << 64) - 1, "blind": 8, "lag": 8}.get(scene, 44)
    return {
        "from": 1,
        "to": head["seq"],
        "through": head["at"],
        "scope": head["scope"],
        "bits": f"{m:016x}",
        "complete": scene != "gap",
    }


def board(scene, kind, base, head, second, reply, order, at):
    old = scene == "lag"
    current = second if old else head
    terms = list(rows(scene, old, scene == "blind").values())
    signal = mask(scene, current)
    changed = [k for i, k in enumerate(KEYS) if int(signal["bits"], 16) & (1 << i)]
    need_fallback = old or (scene == "gap" and kind != "board")
    saved = {k: wave.truth("plain", k) for k in KEYS}
    if kind == "bits":
        same(reply, signal, "bitset")
        verdict = cp.plan(
            {"base": base, "head": head, "watch": order, "signal": reply}, now=at
        )
        verify = [k for k in order if k in changed or need_fallback]
        use = [k for k in order if k not in verify]
        same(
            verdict,
            {
                "state": "ready",
                "reuse": use,
                "verify": verify,
                "why": "fallback" if need_fallback else "matched",
            },
            "selection",
        )
        return (None, []) if need_fallback else ({k: saved[k] for k in use}, verify)
    if kind == "board":
        same(reply, {"head": current, "rows": terms}, "public snapshot")
    else:
        same(
            reply,
            {
                "signal": signal,
                "changes": [[KEYS.index(k), terms[KEYS.index(k)]] for k in changed],
            },
            "changed rows",
        )
    values = delta.amounts(
        base, head, order, saved, reply, now=at, full=kind == "board"
    )
    expected = {
        k: wave.truth("plain" if scene == "blind" else prices(scene), k) for k in order
    }
    same(values, None if need_fallback else expected, "public totals")
    return values, []


def visible(t, scene, c):
    start = t["start"]
    same(len(t["frames"]), 64, "samples")
    check(set(t["sent"]) <= set(FACES), "screen ids")
    for i, k in enumerate(FACES):
        label = t["sent"].get(k)
        valid = wave.truth(prices(scene), k)
        ok = valid is not None and valid <= 100000
        c["displayOpportunities"] += int(ok)
        if label:
            a, b, tag = label
            check(
                t["answers"][k][0] <= a < start + 700 * MS
                and a < b <= t["finish"]
                and type(tag) is int
                and tag > 0,
                "issue",
            )
            same(t["answers"][k][1], wave.truth("plain", k), "display amount")
            c["issued"] += 1
        last = start - 1
        low = None
        painted = False
        longest = 0
        for tick, frame in enumerate(t["frames"]):
            same(len(frame), 8, "desktop count")
            ns, pixel = frame[i]
            check(last <= ns and ns >= start + tick * 25 * MS, "frame time")
            check(pixel in ("blank", "unknown", k), "unrecognized notification")
            c["unknownFrames"] += int(pixel == "unknown")
            if pixel == k:
                check(label and label[0] <= ns, "unsolicited")
                painted = True
                if low is None or ns - last > 100 * MS:
                    low = ns
                if ns < start + 1350 * MS:
                    longest = max(longest, ns - low)
            else:
                low = None
            last = ns
        check(low is None, "display ends")
        c.update(
            visible=int(painted),
            timely=int(ok and longest >= 500 * MS),
            badDisplay=int(painted and not ok),
        )


def trial(t, scene, arm, sale, base, head, second, order, stats):
    fmt, method = arm
    start = t["start"]
    finish = t["finish"]
    begin = t["publish"]["end"]
    cutoff = start + 700 * MS
    check(
        begin < start < finish and t["frames"][-1][-1][0] < base["until"] * MS, "budget"
    )
    same([t["format"], t["method"]], [fmt, method], "order")
    data, ends, size = design.feed.read(sale, fmt, True)
    same(ends, dict.fromkeys(KEYS, base["until"]), "deadlines")
    same(size, t["size"], "format size")
    saved = {r["sku"]: r["price"] for r in data["items"]}
    same(saved, {k: wave.truth("plain", k) for k in KEYS}, "initial reading")
    c = Counter(trials=1, targets=64, completionUs=(finish - start) // 1000)
    calls = iter(t["calls"])
    after = start
    expected = {}
    why = None
    carts = []
    full = method == "full"

    def received(values):
        if after >= cutoff:
            check(not set(t["answers"]) & set(values), "late use")
            return
        for key, v in values.items():
            if key not in t["answers"]:
                check(finish >= cutoff, "omitted")
                continue
            ns, total = t["answers"][key]
            check(after <= ns < cutoff and ns <= finish, "decision")
            same(total, v, "quote")
            expected[key] = v

    if method == "old":
        received(saved)
    elif method == "cart":
        carts = order
    elif method in ("board", "bits", "patch"):
        q = next(calls)
        same(request(q, "head", stats, c, after), head, "independent head")
        part = next(calls)
        reply = request(part, method, stats, c, q["end"])
        after = part["end"]
        current, carts = board(
            scene, method, base, head, second, reply, order, after // MS
        )
        full = current is None
        why = "fallback" if full else "matched"
        if not full:
            received(current)
    same(t["why"], why, "recovery")
    c["fallbacks"] += int(why == "fallback")
    work = [("full", order)] if full else [("cart", [k]) for k in carts]
    for kind, keys in work:
        q = next(calls, None)
        if not q:
            check(finish >= cutoff, "stopped before deadline")
            break
        check(after <= q["start"] < q["end"] <= finish, "cart order")
        result = wave.probe(q, (kind, keys), prices(scene), stats, c)
        c.update(bodyBytes=q["trace"][0][5], elapsedUs=(q["end"] - q["start"]) // 1000)
        after = q["end"]
        received(result)
    check(after <= finish, "completion")
    same(list(calls), [], "stray request")
    same(sorted(t["answers"]), sorted(expected), "decision set")
    for k in KEYS:
        value = wave.truth(prices(scene), k)
        approved = value is not None and value <= 100000
        c["eligible"] += int(approved)
        if k not in expected:
            c["missed"] += 1
            continue
        answer = expected[k]
        c.update(
            decided=1,
            correct=int(value == answer),
            caught=int(approved and answer == value),
            wrong=int(value != answer),
        )
    visible(t, scene, c)
    return c


def checkpoint(section, scene, stats, refs, prev):
    same(section["scene"], scene, "scenario")
    sale = section["sale"]
    until = wave.catalog(sale, "plain", 30) + 30000
    check(prev <= sale["state"]["at"] * MS, "new edition")
    first = observe(
        section["initial"],
        "start",
        1,
        scene,
        stats,
        refs["history"],
        sale["ready"] * MS,
    )
    base = {**first, "skus": KEYS, "until": until}
    mid = section["mid"]
    same(mid["counts"], [2, 2, 0], "middle")
    check(section["initial"]["end"] <= mid["at"] * MS, "transition")
    second = observe(
        section["second"], "next", 2, scene, stats, refs["history"], mid["at"] * MS
    )
    q = section["middle"]
    data = request(q, "full", stats, refs["oracle"], section["second"]["end"])
    check(q["start"] // MS <= data["at"] <= q["end"] // MS, "middle timestamp")
    same(
        data,
        {
            "at": data["at"],
            "quantity": 1,
            "currency": "KRW",
            "zone": "04524",
            "rows": rows(scene, True),
        },
        "intermediate quote",
    )
    end = section["final"]
    same(end["counts"], [2, 2, int(scene != "quiet")], "final")
    check(q["end"] <= end["at"] * MS, "final update")
    seq = 4 if scene == "gap" else 3
    observe(
        section["third"],
        {"gap": "gap", "blind": "blind"}.get(scene, "next"),
        seq,
        scene,
        stats,
        refs["history"],
        end["at"] * MS,
    )
    final = section["finalValues"]
    check(section["third"]["end"] <= final["start"], "oracle order")
    wave.probe(final, ("full", KEYS), prices(scene), stats, refs["oracle"])
    prev = final["end"]
    return sale, base, second, seq, prev


def audit(shop, rep):
    validate_install(shop)
    wave.screens(shop)
    ids = shop["expanded"]
    same(list(ids), KEYS, "public group")
    check(
        len(set(ids.values())) == 64
        and all(ids[k] == v for k, v in shop["ids"].items()),
        "stable ids",
    )
    direction = -1 if rep else 1
    order = KEYS[::direction]
    stats = iter(shop["metrics"])
    wave.probe(shop["warm"], ("cart", ["OW-A"]), "warm", stats, Counter())
    refs = defaultdict(Counter)
    same(list(shop["bench"]), ["plain", "risk"][::direction], "references")
    prev = shop["warm"]["end"]
    for condition, b in shop["bench"].items():
        until = wave.catalog(b["sale"], condition, 30) + 30000
        check(
            prev
            <= b["sale"]["state"]["at"] * MS
            <= b["sale"]["ready"] * MS
            <= b["full"]["start"],
            "reference clocks",
        )
        quotes = wave.probe(b["full"], ("full", order), condition, stats, refs["full"])
        prev = b["full"]["end"]
        for k, q in zip(order, b["carts"], strict=True):
            check(prev <= q["start"] < q["end"] < until * MS, "reference order")
            actual = wave.probe(q, ("cart", [k]), condition, stats, refs["cart"])
            same(actual[k], quotes[k], "cart vs group")
            prev = q["end"]
    output = []
    for scene, section in zip(SCENES[::direction], shop["trials"], strict=True):
        sale, base, second, seq, prev = checkpoint(section, scene, stats, refs, prev)
        arms = list(product(FORMATS, METHODS))[::direction]
        for t, arm in zip(section["trials"], arms, strict=True):
            seq += 1
            publication = Counter()
            head = observe(
                t["publish"],
                "blind" if scene == "blind" else "next",
                seq,
                scene,
                stats,
                publication,
                prev,
            )
            score = trial(t, scene, arm, sale, base, head, second, order, stats)
            prev = t["frames"][-1][-1][0]
            output.append((scene, *arm, publication, score))
    same(list(stats), [], "unattributed requests")
    return refs, output


def compute():
    reference = defaultdict(Counter)
    costs = defaultdict(Counter)
    methods = defaultdict(Counter)
    by_scene = {s: defaultdict(Counter) for s in SCENES}
    by_format = {s: defaultdict(Counter) for s in FORMATS}
    for mode in PINS:
        refs, records = audit(load(mode), mode == "repeat")
        for k, v in refs.items():
            reference[k].update(v)
        for scene, fmt, method, pub, score in records:
            costs[method].update(pub)
            methods[method].update(score)
            by_scene[scene][method].update(score)
            by_format[fmt][method].update(score)
    return {
        "inputs": PINS,
        "reference": reference,
        "refresh": costs,
        "methods": methods,
        "scenes": by_scene,
        "formats": by_format,
    }


if __name__ == "__main__":
    result = compute()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("x") as f:
            json.dump(result, f, sort_keys=True, indent=2)
            f.write("\n")
    same(json.loads(OUT.read_bytes()), result, "aggregate")
    print(json.dumps(result["methods"]))

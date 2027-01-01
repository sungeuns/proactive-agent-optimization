"""Rebuild the timing factorial from the independent guest cart and four screens."""

import gzip
import io
import json
import sys
import zipfile
from functools import lru_cache
from statistics import median
from types import SimpleNamespace

from tools import offerwatch_renew_lotwake as wake

from . import catch_renew_lotkeep as keep_score
from . import catch_renew_lotwake_capture as lab
from .catch_renew_cartbell_score import score, spans
from .catch_renew_readycast import exact, need, old, stamps

OUT = keep_score.OUT.with_name("catch-renew-lotwake.json")
PINS = {
    False: {
        "first": "95d69d81c99e16fb08536508e9d66934a74a034876dd29788221849d35984fb8",
        "repeat": "78ddbcffd9503d468e8fcc28145cb3e9a3d4cd46d8c25a46690fe185abe22ccd",
    },
    True: {
        "first": "1efe1cc02226a73a4ca3632de133c1c40105a3a449441b27873cd751e2a8699d",
        "repeat": "0de754fa8fb56ed4f8d5c4c0c8fee9dd3d88d902b00d044dc3bbc73a7689f69b",
    },
}
LANES = ("htmlTimer", "historyTimer", "htmlReady", "historyReady")
base = keep_score.baseline
keep = wake.keep


@lru_cache(maxsize=1)
def original():
    raw = OUT.with_name("catch-renew-lotwake-initial-build.json.gz").read_bytes()
    exact(
        old.lab.digest(raw),
        "bdbf618071ec90d3cdb8d13fbd2a2998fd7115c1b8a3fbf9065a4d4ac9218110",
    )
    archived = json.loads(gzip.decompress(raw))
    name = "optional/catch_renew_lotwake_capture.py"
    sources = lab.sources()
    del sources["research/catch-renew-lotwake-cutoff-plan.ko.md"]
    sources[name] = old.lab.digest(archived.pop(name).encode())
    with zipfile.ZipFile(io.BytesIO(lab.kit.app())) as z:
        files = {n: z.read(n) for n in z.namelist()}
    need(archived.keys() <= files.keys())
    files.update({k: v.encode() for k, v in archived.items()})
    sources["LotWake.pyz"] = old.lab.digest(lab.kit._zip(files))
    return sources


def load(mode, cut=False):
    path = (
        lab.path(mode)
        if cut
        else OUT.with_name("catch-renew-lotwake-" + mode + ".json.gz")
    )
    raw = path.read_bytes()
    exact(old.lab.digest(raw), PINS[cut][mode])
    decoded = gzip.decompress(raw)
    data = json.loads(decoded, object_pairs_hook=old.lab.unique)
    need(old.lab.canonical(data) == decoded)
    exact(data["mode"], mode)
    return data


def separate(doc, cut=False):
    """Only the first (worker zero) 21 belongs in the score."""
    rows = []
    extra = 0
    rev = lab.lab.reverse(doc["mode"])
    exact(lab.lab.store.twin.CARTS, 3)
    for row, (step, req) in zip(doc["rows"], lab.plan(doc["mode"]), strict=True):
        exact([row["step"], row["request"]], [step, req])
        record = row["store"]
        carts = record["carts"]
        exact(len(carts), len(req["orders"]))
        if req["rule"] == "other":
            exact(len(carts), 9)
            seen = {}
            for idx in range(1, 9):
                c = carts[idx]
                pair = tuple(req["orders"][idx])
                stamps(
                    record["sellerEnd"], c["cartStart"], c["cartEnd"], row["received"]
                )
                if idx >= 3:
                    stamps(carts[idx - 3]["cartEnd"], c["cartStart"])
                valid = base.cart(c, list(pair), req["unit"], rev != (idx > 4))
                exact(valid, pair[0] <= 1)
                if idx > 4:
                    need(idx % 3 != seen[pair])
                else:
                    seen[pair] = idx % 3
                if pair == (2, 1):
                    need(idx % 3 != 0)
                extra += 1
            exact(sorted(seen), [(1, 1), (1, 2), (2, 1), (2, 2)])
        else:
            exact(len(carts), 1)
        rows.append(
            {
                **row,
                "store": {**record, "carts": carts[:1]},
                "request": {**req, "orders": req["orders"][:1]},
            }
        )
    experiment = SimpleNamespace(
        sources=lab.sources if cut else original, plan=lab.previous.plan
    )
    return base.shop({**doc, "rows": rows}, experiment), extra


def evidence(rows, items):
    seller = keep.create(lab.MARKET)
    devices = [keep.create(lab.MARKET, lab.kit.CONFIG) for _ in range(2)]
    simple = keep.create(lab.MARKET, lab.kit.CONFIG)
    without = keep.create(lab.MARKET, lab.kit.CONFIG)
    traffic = 0
    for i, row in enumerate(rows):
        stamps(row["received"], row["committed"])
        if i:
            prev = rows[i - 1]
            stamps(prev["committed"], row["ask"])
            for x in prev.get("reads", []):
                stamps(x["returned"], row["ask"])
        values = lab.input_row(row["store"])
        packet = wake.publish(seller, values)
        exact(packet, row["seller"])
        if i == 1:
            need("reads" not in row and "signal" not in row)
            continue
        after = row["store"]["after"]
        due = after + (row["step"][1] * 1000 if i == 2 else 0)
        stamps(row["committed"], row["signal"])
        exact(sorted(x["mode"] for x in row["reads"]), [0, 1])
        for obs in row["reads"]:
            side = obs["mode"]
            stamps(row["signal"], obs["begin"], obs["got"], obs["returned"])
            if obs["reason"] == "ready":
                need(i == 2 and side == 1 and due > row["signal"])
            else:
                exact(obs["reason"], "timer")
                stamps(due, obs["begin"])
            need(obs["traffic"] > len(keep.encode(packet)))
            exact(obs["packet"], packet)
            traffic += obs["traffic"]
            req = {"now": obs["got"] // 1000, "packet": packet, "cancel": []}
            actual = wake.accept(devices[side], req)
            exact(actual, obs["decision"])
            exact(actual["result"], "current")
            if i != 2:
                exact(actual["inbox"], {})
            if side == 0:
                amount = keep.accept(simple, {**req, "packet": packet["head"]})
                if i == 2:
                    quantity = bool(amount["changed"])
    a, b, c, d = map(keep_score.basket, items)
    need(not d)
    truth = c and not (a and b)
    saved = not a and c
    middle = rows[1]["store"]
    exact(
        quantity,
        saved
        or (c and middle["seller"]["product"] is not None and not items[1][3][(2, 1)]),
    )
    pub = keep.create(lab.MARKET)
    for i, row in enumerate(rows[:3]):
        pkt = wake.publish(pub, {**lab.input_row(row["store"]), "probes": None})
        if i != 1:
            decision = wake.accept(
                without, {"now": row["committed"] // 1000, "packet": pkt, "cancel": []}
            )
    priced = bool(decision["changed"])
    exact(priced, saved or (c and middle["seller"]["product"] is not None and not b))
    public = [
        item[0]["unit"] == 96000 and base.common.fits((2, 1), item[2]["html"])
        for item in items
    ]
    form = not public[0] and public[2]
    for obs in rows[2]["reads"]:
        exact(obs["predictions"], [form, bool(obs["decision"]["changed"])])
        exact(
            obs["decision"]["inbox"].get("one", {}).get("total"),
            292000 if obs["predictions"][1] else None,
        )
        exact(obs["predictions"][1], truth)
    for obs in rows[3]["reads"]:
        exact(obs["decision"]["withdrawn"], ["one"] if truth else [])
    return truth, [saved, quantity, priced], traffic


def verify(doc, cut=False):
    records, extra = separate(doc, cut)
    screen = doc["trial"]["stream"]
    frames = screen["frames"]
    exact(len(doc["templates"]), 4)
    for m in doc["templates"]:
        exact(sorted(m.values()), ["blank", "exact", "wrong"])
    unknown = 0
    previous = screen["start"]
    for frame in frames:
        exact(len(frame), 4)
        for t, u, state in frame:
            stamps(previous, t, u, screen["end"])
            previous = u
            need(state in ("exact", "unknown", "blank"))
            unknown += state == "unknown"
    for edge in (frames[0], frames[-1]):
        exact([x[-1] for x in edge], ["blank"] * 4)
    views = list(zip(*frames, strict=True))
    events = iter(screen["events"])
    cases = []
    order = [1, 0] if doc["mode"] == "repeat" else [0, 1]
    traffic = 0
    for j in range(0, len(records), 4):
        rows = doc["rows"][j : j + 4]
        truth, ablation, n = evidence(rows, records[j : j + 4])
        traffic += n
        first, _, back, close = rows
        cause, delay, _ = back["step"]
        start = back["store"]["after"]
        stop = close["store"]["before"]
        end = close["store"]["after"]
        until = doc["rows"][j + 4]["ask"] if j + 4 < len(records) else screen["end"]
        stamps(start + 1240000, stop, end, until)
        before = {obs["mode"]: obs for obs in back["reads"]}
        if cut:
            exact(back["expires"], start // 1000 + 1240)
            for o in back["reads"]:
                stamps(o["returned"], o["decided"])
                exact(o["gate"], wake.due(o["decided"] // 1000, back["expires"]))
        refs = {}
        for phase, row in enumerate((back, back if cut else close)):
            for obs in row["reads"]:
                arm = obs["mode"]
                for pos in order:
                    k = arm * 2 + pos
                    if not before[arm]["predictions"][pos] or (
                        cut and not obs["gate"]["show"]
                    ):
                        continue
                    label, value, index, sent, begin, done, ref = next(events)
                    exact(index, j + 2)
                    stamps(obs["returned"], sent, begin, done, until)
                    need(ref > 0)
                    if cut:
                        stamps(
                            (obs["gate"]["close"] * 1000 if phase else obs["decided"]),
                            sent,
                        )
                    if not phase:
                        exact([label, value], [k + 1, 292000])
                        refs[k] = (ref, begin)
                    else:
                        exact([label, value, ref], ["close", k + 1, refs[k][0]])
        lanes = []
        for i, view in enumerate(views):
            part = [p for p in view if first["ask"] <= p[0] and p[1] < until]
            exacts = [p for p in part if p[2] == "exact"]
            if exacts:
                need(i in refs)
                stamps(refs[i][1], exacts[0][1])
                need(any(p[2] == "blank" and p[0] > exacts[-1][1] for p in part))
            _, early = spans(part, first["ask"], start)
            need(not early)
            declared = back["expires"] * 1000 if cut else stop
            result = score(part, start, min(stop, declared), end, until)
            _, past = spans(part, declared, until)
            lanes.append(
                {
                    "pastMs": sum(past) // 1000,
                    "requested": i in refs,
                    "notice": bool(exacts),
                    "visibleMs": result["valid"],
                    "firstMs": result["first"],
                    "lateMs": result["stale"],
                }
            )
        cases.append(
            {
                "mode": doc["mode"],
                "scene": cause,
                "delay": delay,
                "eligible": truth,
                "windowUs": stop - start,
                "ablation": ablation,
                "signalUs": back["signal"] - start,
                "reason": before[1]["reason"],
                "readyUs": [before[m]["returned"] - start for m in range(2)],
                "lanes": lanes,
            }
        )
    need(next(events, None) is None)
    return cases, {
        "samples": 4 * len(frames),
        "unknown": unknown,
        "evaluations": len(records),
        "probes": extra,
        "notices": len(screen["events"]) // 2,
        "reads": sum(len(r.get("reads", [])) for r in doc["rows"]),
        "traffic": traffic,
    }


def group(rows):
    outcomes = {}
    for i, lane in enumerate(LANES):
        positive = [r["lanes"][i] for r in rows if r["eligible"]]
        negative = [r["lanes"][i] for r in rows if not r["eligible"]]
        residuals = [x["lateMs"] for x in positive if x["notice"]]
        outcomes[lane] = {
            "timely": {
                str(t): sum(x["visibleMs"] >= t for x in positive)
                for t in (250, 500, 750)
            },
            "detected": sum(x["notice"] for x in positive),
            "false": sum(x["notice"] for x in negative),
            "residualMs": sum(residuals),
            "pastMs": sum(x["pastMs"] for x in positive),
            "medianResidualMs": median(residuals) if residuals else None,
        }
    return {
        "total": len(rows),
        "eligible": sum(r["eligible"] for r in rows),
        "lanes": outcomes,
        "earlyReads": sum(r["reason"] == "ready" for r in rows),
        "medianSignalUs": median(r["signalUs"] for r in rows),
        "medianReadyUs": [median(r["readyUs"][i] for r in rows) for i in range(2)],
        "replay": [sum(r["ablation"][i] for r in rows) for i in range(3)],
    }


def report(cut=False):
    first, a = verify(load("first", cut), cut)
    repeat, b = verify(load("repeat", cut), cut)
    exact(
        [(r["scene"], r["delay"], r["eligible"]) for r in first],
        [(r["scene"], r["delay"], r["eligible"]) for r in repeat[::-1]],
    )
    cases = first + repeat
    return {
        "first": a,
        "repeat": b,
        "screens": group(cases),
        "cases": cases,
        "delays": {
            str(d): group([r for r in cases if r["delay"] == d])
            for d in lab.previous.WAITS
        },
    }


if __name__ == "__main__":
    data = {"initial": report(), "cutoff": report(True)}
    raw = old.lab.canonical(data)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
    print({k: r["screens"] for k, r in data.items()})

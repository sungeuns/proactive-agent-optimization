"""Replay public changes without a personalised trigger. Persist only aggregate counts."""

import gzip
import json
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from multiprocessing import get_context
from pathlib import Path

from . import catch_renew_firstdesk_history_trigger as trigger

source = trigger.source
ROOT, data, need = source.ROOT, source.data, source.need
PLAN = ROOT / "research/catch-renew-firstrelay-history-plan.ko.md"
WIDTH = 100
STRIDE = 8
SHARES = tuple(map(str, source.RATES))
COST = "requests gzip rows"
METHODS = ("full", "delta", "choice", "new")


def pins():
    sha = source.previous.sha
    return {"plan": sha(PLAN), "source": sha(Path(__file__)), "base": trigger.pins()}


def delta(base, current):
    result = {k: v for k, v in current.items() if base.get(k) != v}
    result.update(dict.fromkeys(base.keys() - current.keys(), data.GAP))
    return result


def apply(base, edits):
    result = base.copy()
    for key, v in edits.items():
        if v == data.GAP:
            need(key in result)
            del result[key]
        else:
            need(result.get(key) != v)
            result[key] = v
    return result


def pages(tick, kind, anchor, mapping):
    """Return the compressed JSON pages. A public empty page records its edition."""
    entries = sorted(mapping.items())
    n = max(kind != "get", source.ceildiv(len(entries), WIDTH))
    return [
        gzip.compress(
            data.encode(
                [
                    tick,
                    kind,
                    anchor,
                    i + 1,
                    int(n),
                    entries[i * WIDTH : (i + 1) * WIDTH],
                ]
            ),
            compresslevel=6,
            mtime=0,
        )
        for i in range(n)
    ]


def receive(packets, tick, kind, anchor):
    need(packets or kind == "get")
    result = {}
    prev = ""
    for i, p in enumerate(packets, 1):
        record = json.loads(gzip.decompress(p))
        need(len(record) == 6 and record[:5] == [tick, kind, anchor, i, len(packets)])
        rows = record[5]
        need(
            len(rows) == WIDTH
            if i < len(packets)
            else (
                0 < len(rows) <= WIDTH
                or len(packets) == 1
                and not rows
                and kind != "get"
            )
        )
        for key, v in rows:
            need(type(key) is str and len(key) == 16 and key > prev)
            need(
                type(v) is int
                and v >= data.GAP
                and (kind in ("delta", "get") or v != data.GAP)
            )
            result[key] = v
            prev = key
    return result


def send(tick, kind, anchor, mapping):
    packets = pages(tick, kind, anchor, mapping)
    body = receive(packets, tick, kind, anchor)
    need(body == mapping)
    return body, {
        "requests": len(packets),
        "gzip": sum(map(len, packets)),
        "rows": len(body),
    }


def cheaper(full, changes):
    return (full["requests"], full["gzip"]) <= (changes["requests"], changes["gzip"])


def board(table, aliases, used):
    current = {}
    for key, row in table.items():
        if key not in aliases:
            name = source.product_sort(key)[-8:].hex()
            need(name not in used)
            used.add(name)
            aliases[key] = name
        current[aliases[key]] = source.previous.code(*row)
    return current


def selected(keys, share):
    return {k for k in keys if int(k, 16) % 100 < int(share)}


def empty_watch():
    return {"found": set(), "given": set(), "ready": 0, "history": [], "registered": []}


def local(watch, share, tick, current, news):
    # Act before looking at the target or at any future panel.
    known = watch["found"]
    prior = {k: current.get(k, data.GAP) for k in known}
    answer, cost = send(tick, "get", 0, prior)
    fresh = selected(news, share)
    need(not fresh.intersection(known))
    known.update(fresh)
    answer.update({k: news[k] for k in fresh})
    active = {k: v for k, v in answer.items() if v != data.GAP}
    want = {k: current[k] for k in selected(current, share)}
    need(active == want)
    watch["history"].append(active)
    paid = watch["given"]
    ready = {k for k, v in want.items() if v > 0}
    watch["ready"] += len(ready)
    paid.update(ready)
    registered, cost2 = send(
        tick, "get", 0, {k: current.get(k, data.GAP) for k in paid}
    )
    need(ready == {k for k, v in registered.items() if v > 0})
    watch["registered"].append(registered)
    return {"prior": cost, "direct": cost2}


def evidence(history, distance=STRIDE):
    """Evaluate exact reason combinations *after* replay. No support labels in transport."""
    out = [0] * 4
    for i, row in enumerate(history[:-distance]):
        later = history[i + distance]
        middle = history[i + 1 : i + distance]
        for key, price in row.items():
            if price <= 0 or not 0 < later.get(key, 0) <= price:
                continue
            inside = [x.get(key, data.GAP) for x in middle]
            out[int(max(inside) > price) + 2 * int(data.OFF in inside)] += 1
    return out


def analyze(tables):
    aliases = {}
    used = set()
    previous = {}
    saved = {}
    anchor = 0
    archive = []
    watches = {k: empty_watch() for k in SHARES}
    first = set()
    records = []
    for tick, table in enumerate(tables, 1):
        new = board(table, aliases, used)
        whole, full = send(tick, "full", 0, new)
        if tick == 1:
            direct = whole
            changed = full
        else:
            patch, changed = send(tick, "delta", tick - 1, delta(previous, new))
            direct = apply(previous, patch)
        need(direct == new)
        if anchor == tick - 1:
            option, increment = direct, changed
        elif not anchor:
            option, increment = whole, full
        else:
            patch, increment = send(tick, "delta", anchor, delta(saved, new))
            option = apply(saved, patch)
        need(option == whole)
        reset = not anchor or not whole or cheaper(full, increment)
        decision = full if reset else increment
        actual = whole if reset else option
        need(actual == new)
        if actual:
            anchor = tick
            saved = actual
        previous = direct
        archive.append(actual)
        added, news = send(tick, "new", 0, {k: new[k] for k in new.keys() - first})
        first.update(added)
        need(first == used)
        selected_costs = {
            share: local(watch, share, tick, new, added)
            for share, watch in watches.items()
        }
        records.append(
            {
                "full": full,
                "delta": changed,
                "resumedDelta": increment,
                "reset": reset,
                "choice": decision,
                "new": news,
                "watch": selected_costs,
            }
        )
    labels = {}
    for key, w in watches.items():
        truth = evidence(w["history"])
        need(truth == evidence(w["registered"]))
        if key == "100":
            need(archive == w["history"])
        labels[key] = {
            "ready": w["ready"],
            "discovered": len(w["found"]),
            "registered": len(w["given"]),
            "reasons": truth,
        }
    return {"plates": records, "labels": labels}


def study(name, files, root):
    wool = name == "wool"
    stores = (1002, 1003) if wool else (0, 205)
    panels = {s: [] for s in stores}
    audits = {s: data.tally("rows badKey duplicates empty") for s in stores}
    days = [date.fromisoformat(r["day"]).toordinal() for r in files]
    need(days == sorted(set(days)))
    rows = 0
    for meta in files:
        parts, count = data.panel(root, meta, wool, stores, audits)
        rows += count
        for s in stores:
            panels[s].append(parts[s])
    return {
        "lines": rows,
        "files": len(days),
        "stores": {str(s): analyze(panels.pop(s)) for s in stores},
    }


def capture(root):
    with ProcessPoolExecutor(max_workers=4, mp_context=get_context("spawn")) as pool:
        tasks = {k: pool.submit(study, k, v, root) for k, v in data.files().items()}
        return {"sources": pins(), "markets": {k: v.result() for k, v in tasks.items()}}


if __name__ == "__main__":
    print(json.dumps(capture(ROOT / "artifacts"), sort_keys=True, indent=2))

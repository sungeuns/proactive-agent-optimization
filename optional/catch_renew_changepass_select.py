"""Replay one live origin read per decision and reproduce the encoding choice."""

import json
import zlib
from collections import Counter, defaultdict

from . import catch_renew_changepass as main
from . import catch_renew_changepass_select_capture as capture
from .catch_renew_changepass import KEYS, MS, check, delta, digest, same, wave

PIN = "9c735177d35b2200355ad233c8f13612175ce1b6554a98af7d1766d36493a842"
ORDER = ("single", "choose", "choose", "single") * 3


def load():
    raw = capture.path("first").read_bytes()
    same(digest(raw), PIN, "origin capture")
    doc = json.loads(raw)
    same(doc["sources"], capture.sources(), "source pins")
    same(doc["mode"], "first", "origin sample")
    return doc["shop"]


def size(response):
    body = json.dumps(response, separators=(",", ":")).encode()
    return len(zlib.compress(body, 6)) + 12


def expected(scene, head, choose):
    rows = list(main.rows(scene).values())
    all_rows = {"head": head, "kind": "board", "rows": rows}
    if not choose or scene in ("gap", "blind", "lag"):
        return all_rows
    signal = main.mask(scene, head)
    changed = [
        [i, row] for i, row in enumerate(rows) if (1 << i) & int(signal["bits"], 16)
    ]
    patch = {"head": head, "kind": "patch", "signal": signal, "changes": changed}
    return patch if size(patch) < size(all_rows) else all_rows


def audit(shop):
    main.validate_install(shop)
    ids = shop["expanded"]
    same(list(ids), KEYS, "public order")
    check(
        len(set(ids.values())) == 64
        and all(ids[k] == v for k, v in shop["ids"].items()),
        "stable ids",
    )
    counters = defaultdict(Counter)
    scenes = {}
    refs = defaultdict(Counter)
    stats = iter(shop["metrics"])
    prev = shop["public"]["at"] * MS
    saved = {k: wave.truth("plain", k) for k in KEYS}
    for scene, section in zip(main.SCENES, shop["records"], strict=True):
        _, base, _, seq, prev = main.checkpoint(section, scene, stats, refs, prev)
        (trials,) = section["trials"]
        results = scenes[scene] = defaultdict(Counter)
        for arm, q in zip(ORDER, trials, strict=True):
            c = Counter()
            data = main.request(q, arm, stats, c, prev)
            at = data["head"]["at"]
            prev = q["end"]
            check(
                type(at) is int
                and q["start"] // MS <= at <= prev // MS < base["until"],
                "time",
            )
            head = {"scope": base["scope"], "seq": seq + 1, "at": at}
            same(data, expected(scene, head, arm == "choose"), "choice")
            same(c["bodyBytes"], size(data), "gzip")
            board = data["kind"] == "board"
            payload = {
                k: v for k, v in data.items() if k != "kind" and (board or k != "head")
            }
            totals = delta.amounts(
                base, head, KEYS, saved, payload, now=prev // MS, full=board
            )
            same(
                totals,
                {k: wave.truth(main.prices(scene), k) for k in KEYS},
                "live quote",
            )
            c.update(
                items=len(totals),
                patch=int(not board),
                board=int(board),
                eligible=sum(t is not None and t <= 100000 for t in totals.values()),
            )
            results[arm].update(c)
            counters[arm].update(c)
    same(list(stats), [], "unattributed events")
    return {"methods": counters, "scenes": scenes, "reference": refs}


def compute():
    return audit(load())


if __name__ == "__main__":
    print(json.dumps(compute()))

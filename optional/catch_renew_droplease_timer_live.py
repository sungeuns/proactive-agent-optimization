"""Four launch times with the same final PHP check in two fresh installations."""

import json
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

from tools import offerwatch_renew_droplease_timing as timing

from . import catch_renew_droplease_fence_live as previous

lab = previous.lab
PLAN = previous.PLAN.with_name("catch-renew-droplease-timer-plan.ko.md")
MODES = ("external", "inside", "lead175", "adaptive")


def sources():
    return previous.sources() | {
        str(p.relative_to(previous.ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (Path(__file__).resolve(), PLAN, Path(timing.__file__).resolve())
    }


def design(n):
    blocks = [(k, t) for k in lab.EDITS for t in previous.LENGTHS]
    random.Random(34987).shuffle(blocks)
    seq = [
        (k, t, MODES[(i + j) % 4]) for i, (k, t) in enumerate(blocks) for j in range(4)
    ]
    return seq if n == 1 else seq[::-1]


def trial(store, pool, history, kind, term, mode):
    at = lab.now()
    initial = store._call("save", [*lab.BASE, 0, term])
    history.append(initial["guard"]["entered"] - at)
    lead = {
        "external": 0,
        "inside": term,
        "lead175": 175,
        "adaptive": timing.estimate(history),
    }[mode]
    q = store.quote()
    due = q["end"] + term
    if q["grant"] != due:
        raise ValueError("missing promise")
    probe = pool.submit(lab.probe, store, due)
    write = lab.save(store, lab.EDITS[kind], due - lead)
    cart = store.quote()
    return {
        "kind": kind,
        "term": term,
        "mode": mode,
        "reset": at,
        "lead": lead,
        "initial": initial,
        "quote": q,
        "write": write,
        "probe": probe.result(),
        "cart": cart,
    }


def run():
    previous.HERE.mkdir(parents=True, exist_ok=True)
    data = {"sources": sources(), "runs": []}
    for n in (1, 2):
        history = []
        rows = []
        with previous.shop() as store, ThreadPoolExecutor(1) as pool:
            for i, params in enumerate(design(n), 1):
                rows.append(trial(store, pool, history, *params))
                if i % 4 == 0:
                    print(n, i, flush=True)
        data["runs"].append(rows)
    if data["sources"] != sources():
        raise ValueError("source drift")
    raw = (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode()
    path = previous.HERE / (sha256(raw).hexdigest() + ".json")
    with path.open("xb") as fp:
        fp.write(raw)
    print(path.name, flush=True)


if __name__ == "__main__":
    if sys.argv[1:] != ["--live"]:
        raise SystemExit("explicit --live required")
    run()

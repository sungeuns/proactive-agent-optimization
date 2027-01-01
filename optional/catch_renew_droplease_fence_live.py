"""Measure the actual blocking interval at the isolated PHP mutation site."""

import json
import random
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

from . import catch_renew_droplease_woo_live as lab

woo = lab.fixture
ROOT = woo.ROOT
PLAN = ROOT / "research/catch-renew-droplease-fence-plan.ko.md"
HERE = ROOT / "artifacts/ow-droplease"
LENGTHS = (100, 210, 350, 650)
MODES = ("direct", "external", "inside")


def sources():
    return lab.sources() | {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (
            PLAN,
            Path(__file__).resolve(),
            ROOT / "optional/catch_renew_droplease_fence.php",
            ROOT / "optional/catch_renew_droplease_fence_lab.py",
        )
    }


def design(n):
    pairs = [(k, t) for k in lab.EDITS for t in LENGTHS]
    random.Random(34961).shuffle(pairs)
    if n == 2:
        pairs.reverse()
    for i, (k, t) in enumerate(pairs):
        for j in range(3):
            yield k, t, MODES[(i + (j if n == 1 else 2 - j)) % 3]


def trial(store, pool, kind, term, mode):
    actual = 0 if mode == "direct" else term
    start = store._call("save", [*lab.BASE, 0, actual])
    q = store.quote()
    due = q["end"] + term
    if q["grant"] != (due if actual else None):
        raise ValueError("unexpected term")
    check = pool.submit(lab.probe, store, due)
    write = lab.save(store, lab.EDITS[kind], due if mode == "external" else 0)
    cart = store.quote()
    return {
        "kind": kind,
        "term": term,
        "mode": mode,
        "initial": start,
        "quote": q,
        "write": write,
        "probe": check.result(),
        "cart": cart,
    }


@contextmanager
def shop():
    script = (
        (ROOT / woo.SCRIPT)
        .read_text()
        .replace(
            "optional.catch_renew_crossing_woo_live",
            "optional.catch_renew_droplease_fence_lab",
        )
    )
    with subprocess.Popen(
        ["sh", "-c", script, woo.SCRIPT],
        cwd=ROOT,
        env={"PATH": "/usr/bin:/bin"},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        bufsize=1,
    ) as proc:
        merchant = woo.Merchant(proc)
        try:
            merchant.ready.result(timeout=120)
            yield merchant
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=60)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            merchant.thread.join(5)
        if proc.returncode:
            raise RuntimeError("shop failed")


def run():
    HERE.mkdir(parents=True, exist_ok=True)
    doc = {"sources": sources(), "runs": []}
    for n in (1, 2):
        rows = []
        with shop() as merchant, ThreadPoolExecutor(1) as pool:
            for i, p in enumerate(design(n), 1):
                rows.append(trial(merchant, pool, *p))
                if i % 3 == 0:
                    print(n, i, flush=True)
        doc["runs"].append(rows)
    if sources() != doc["sources"]:
        raise ValueError("source drift")
    raw = (json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n").encode()
    path = HERE / (sha256(raw).hexdigest() + ".json")
    with path.open("xb") as fp:
        fp.write(raw)
    print(path.name, flush=True)


if __name__ == "__main__":
    if sys.argv[1:] != ["--live"]:
        raise SystemExit("explicit --live required")
    run()

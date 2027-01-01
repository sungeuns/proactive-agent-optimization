"""Reproduce a fixed set of synthetic store, HTTP and screen observations."""

import json
import random
import subprocess
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from select import select

from . import catch_renew_dropstart_woo as woo

ROOT = woo.ROOT
LAB = ROOT / "optional/catch_renew_firstpage_lab.cjs"
PLAN = ROOT / "research/catch-renew-firstpage-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-firstpage.json"
ARMS = ("html", "json", "first", "drain", "compact")


def sources():
    return woo.sources() | {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (
            PLAN,
            LAB,
            Path(__file__).resolve(),
            LAB.with_name("catch_renew_firstpage_live.py"),
            LAB.with_name("catch_renew_firstpage_live.php"),
            ROOT / "tools/offerwatch_renew_firstpage.js",
        )
    }


def design(shop):
    rng = random.Random(353)
    cases = [(r, d, "ok") for r in (1, 20, 21, 60, 100, 101) for d in (40, 120)] + [
        (1, 120, s) for s in ("fee", "stock", "off")
    ]
    rng.shuffle(cases)
    for i, (rank, lag, state) in list(enumerate(cases))[:: 1 if shop == 1 else -1]:
        order = ARMS[i % 5 :] + ARMS[: i % 5]
        yield {
            "rank": rank,
            "lag": lag,
            "state": state,
            "shop": shop,
            "limit": 350,
            "order": list(order if shop == 1 else order[::-1]),
            "snapshot": f"shop{shop}-{i}",
        }


@contextmanager
def shop():
    name = woo.gate.SCRIPT
    script = (ROOT / name).read_text()
    src = "optional.catch_renew_crossing_woo_live"
    if script.count(src) != 1:
        raise ValueError("sandbox mismatch")
    with subprocess.Popen(
        ["sh", "-c", script.replace(src, "optional.catch_renew_firstpage_live"), name],
        cwd=ROOT,
        env={"PATH": "/usr/bin:/bin"},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        bufsize=1,
    ) as proc:
        try:
            if (
                not select([proc.stdout], [], [], 120)[0]
                or proc.stdout.readline() != "ready\n"
            ):
                raise RuntimeError("shop not ready")
            yield woo.Merchant(proc)
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        if proc.returncode:
            raise RuntimeError("store shutdown")


def capture():
    doc = {"sources": sources(), "rows": []}
    with subprocess.Popen(
        ["node", LAB],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        cwd=ROOT,
        text=True,
        bufsize=1,
    ) as client:

        def send(obj):
            client.stdin.write(json.dumps(obj) + "\n")
            client.stdin.flush()

        def read():
            if not select([client.stdout], [], [], 30)[0]:
                raise TimeoutError("browser")
            return json.loads(client.stdout.readline())

        try:
            doc["runtime"] = read()
            if doc["runtime"]["op"] != "ready":
                raise RuntimeError("client")
            for n in (1, 2):
                with shop() as store:
                    for case in design(n):
                        batch = store._send("batch", [case["rank"], case["state"]])
                        send(case | batch | {"allowed": case["state"] != "off"})
                        msg = read()
                        while msg["op"] == "quote":
                            send(store._send("quote", None))
                            msg = read()
                        if msg["op"] != "trial":
                            raise ValueError("client")
                        del batch["changes"]
                        doc["rows"].append(case | {"batch": batch, "arms": msg["arms"]})
                        print(
                            n,
                            case["rank"],
                            case["lag"],
                            case["state"],
                            [msg["arms"][k]["ms"] for k in ARMS],
                            flush=True,
                        )
            send(None)
        finally:
            client.stdin.close()
            try:
                client.wait(timeout=15)
            except subprocess.TimeoutExpired:
                client.kill()
                client.wait()
        if client.returncode:
            raise ValueError("browser did not stop cleanly")
    if doc["sources"] != sources():
        raise RuntimeError("capture source drift")
    return doc


if __name__ == "__main__":
    # New measurements never overwrite the pinned reference.
    folder = ROOT / "artifacts/ow-firstpage"
    folder.mkdir(exist_ok=True, parents=True)
    raw = (
        json.dumps(capture(), ensure_ascii=False, separators=(",", ":")) + "\n"
    ).encode()
    dest = folder / (sha256(raw).hexdigest() + ".json")
    dest.write_bytes(raw)
    print(dest.relative_to(ROOT))

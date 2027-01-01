"""Repeat the browser conditions with exactly one active policy and no competing cart."""

import json
import subprocess
from hashlib import sha256
from pathlib import Path
from select import select

from . import catch_renew_firstpage_capture as base

PLAN = base.PLAN.with_name("catch-renew-firstpage-single-plan.ko.md")
OUT = base.OUT.with_name("catch-renew-firstpage-single.json")


def sources():
    return base.sources() | {
        str(p.relative_to(base.ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (Path(__file__).resolve(), PLAN)
    }


def capture():
    doc = {"sources": sources(), "rows": []}
    with subprocess.Popen(
        ["node", base.LAB],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        cwd=base.ROOT,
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
                with base.shop() as store:
                    for case in base.design(n):
                        batch = store._send("batch", [case["rank"], case["state"]])
                        arms = {}
                        for arm in case["order"]:
                            send(
                                case
                                | batch
                                | {"allowed": case["state"] != "off", "order": [arm]}
                            )
                            msg = read()
                            if msg["op"] == "quote":
                                send(store._send("quote", None))
                                msg = read()
                            if msg["op"] != "trial" or list(msg["arms"]) != [arm]:
                                raise ValueError("concurrent client")
                            arms.update(msg["arms"])
                        del batch["changes"]
                        doc["rows"].append(case | {"batch": batch, "arms": arms})
                        print(
                            n,
                            case["rank"],
                            case["lag"],
                            case["state"],
                            [arms[k]["ms"] for k in base.ARMS],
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
    folder = base.ROOT / "artifacts/ow-firstpage"
    folder.mkdir(exist_ok=True, parents=True)
    raw = (
        json.dumps(capture(), ensure_ascii=False, separators=(",", ":")) + "\n"
    ).encode()
    dest = folder / (sha256(raw).hexdigest() + ".json")
    dest.write_bytes(raw)
    print(dest.relative_to(base.ROOT))

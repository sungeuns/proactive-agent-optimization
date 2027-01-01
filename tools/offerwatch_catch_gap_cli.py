"""Host entry point for CheckPlan's optional discovery mode."""

import sys
import tempfile
import zipfile
from pathlib import Path

from tools import offerwatch_catch_gap_device as agent

w = agent.w
need = w.need


def scan_input(ticket, checked_ms, raw):
    data = {"ticket": ticket, "checked_ms": checked_ms, "products": w.read(raw)}
    packet = w.encode(data).encode("utf8")
    if len(packet) > 131072:
        raise ValueError("scan input too large")
    return packet


def example(base):
    slots = [base + i * 8000 for i in range(8)]
    skus = [f"WX-{n + 1}" for n in range(6)]
    rows = [
        {"sku": skus[i], "start_ms": slots[a] - 2000, "end_ms": slots[z] + 6000}
        for i, (a, z) in enumerate(((0, 1), (1, 3), (3, 4)))
    ]
    return {
        "policy": {
            "consent": False,
            "slots_ms": slots,
            "skus": skus,
            "visits": 2,
            "settle_ms": 1000,
            "reserve_ms": 5000,
            "grace_ms": 500,
            "until_ms": slots[-1] + 8000,
        },
        "rows": rows,
        "max_gap": 3,
        "priority": "spread",
        "cap": 100000,
        "allow_catalog": False,
    }


def demo(products, carts):
    base = 1800000000000
    t = base - 10000

    def clock():
        return t

    doc = example(base)
    doc["policy"]["consent"] = True
    doc["allow_catalog"] = True
    with tempfile.TemporaryDirectory() as folder:
        store = Path(folder) / "state.db"

        def invoke(op, data=None):
            return agent.device(store, op, data, clock=clock)

        plan = invoke("start", doc)
        t = plan["times_ms"][0]
        issued = invoke("take")
        proof = {"ticket": issued["ticket"]}
        selected = invoke("scan", proof | {"products": products, "checked_ms": t})
        need(selected["skus"] == ["WX-1", "WX-4"])
        verified = []
        for sku in selected["skus"]:
            charge = proof | carts[sku] | {"checked_ms": t}
            info = invoke("quote", charge)
            need(info["status"] == "verified")
            need(invoke("quote", charge)["status"] == "spent")
            verified.append(
                {
                    "sku": sku,
                    "total": info["total"],
                    "end_known": info["announced_end_ms"] is not None,
                }
            )
        need(invoke("cancel")["status"] == "cancelled")
        need(invoke("guard", proof)["status"] == "cancelled")
        return {"simulation": True, "verified": verified, "displays": 0, "orders": 0}


def sample_files():
    root = Path(sys.argv[0]).absolute()
    if zipfile.is_zipfile(root):
        with zipfile.ZipFile(root) as z:
            return [w.read(z.read(name)) for name in ("products.json", "bills.json")]
    return [
        w.read((root.parent.parent / name).read_bytes())
        for name in ("products.json", "bills.json")
    ]


def session(path):
    """Process local host proofs in order. Reopen the same DB for each decision."""
    while True:
        line = sys.stdin.buffer.readline(131074)
        if not line:
            return ""
        need(line.endswith(b"\n"))
        packet = w.read(line[:-1])
        w.fields(packet, "op", "data")
        need(packet["op"] in ("scan", "quote", "guard"))
        result = agent.device(path, packet["op"], packet["data"])
        print(w.encode(result), flush=True)


def execute(args):
    if args == ["example"]:
        return example(agent.now() + 60000)
    if args == ["demo"]:
        return demo(*sample_files())
    if args == ["preview"]:
        return agent.priority.prepare(
            w.read(sys.stdin.buffer.read(131073)), preview=True
        )
    need(len(args) == 2)
    op, path = args
    if op == "session":
        return session(path)
    if op == "wait":
        return agent.wait(path)
    data = (
        w.read(sys.stdin.buffer.read(131073))
        if op in ("start", "guard", "scan", "quote")
        else None
    )
    return agent.device(path, op, data)

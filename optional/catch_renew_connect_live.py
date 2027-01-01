"""Wall-clock local comparison. No external calls, orders, or customer records."""

import json
import re
import subprocess
import tempfile
import time
from hashlib import sha256
from pathlib import Path

from tools import offerwatch_renew_connect_claim as guard
from tools.offerwatch_renew_connect_cli import iso

agent = guard.agent
need = agent.need
ROOT = Path(__file__).resolve().parents[1]
OFFSETS = [4, 7, 2, 9, 0, 5, 1, 8, 3, 6]
LABELS = [f"plain-{i}" for i in range(10)] + ["fast", "dated", "json", "tsv"]
HEADER = [
    "id",
    "price",
    "sale_price",
    "sale_price_effective_date",
    "availability",
    "shipping",
]
SCREEN = Path(__file__).with_name("catch_renew_connect_screen.cjs")


def sources():
    names = [
        Path(__file__),
        SCREEN,
        ROOT / "research/catch-renew-connect-screen-plan.ko.md",
        ROOT / "tools/lantern_latch_pulse_csv.py",
        *sorted((ROOT / "tools").glob("offerwatch_renew_connect*.py")),
    ]
    return {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in names}


def export(fmt, base, at):
    rows = [HEADER]
    for i, off in enumerate(OFFSETS):
        t = base + i * 10 + off
        listed = t <= at < t + 1 or (at < t and fmt in ("dated", "json", "tsv"))
        for k in range(5):
            rows.append(
                [
                    f"P{i}{k}",
                    "120000 KRW",
                    "95000 KRW" if listed else "",
                    iso(t) + "/" + iso(t + 1) if listed else "",
                    "in_stock",
                    "KR:::5000 KRW",
                ]
            )
    if fmt == "tsv":
        return tsv(rows)
    if fmt == "json":
        return agent.encode(
            [dict(zip(HEADER, r, strict=True)) for r in rows[1:]]
        ).encode()
    return (
        "<table>"
        + "".join("<tr><td>" + "</td><td>".join(row) + "</td></tr>" for row in rows)
        + "</table>"
    ).encode()


def tsv(rows):
    return "".join("\t".join(row) + "\n" for row in rows).encode()


def read(fmt, raw):
    if fmt == "json":
        return tsv([HEADER] + [[row[n] for n in HEADER] for row in json.loads(raw)])
    if fmt == "tsv":
        return raw
    # Exact fixture grammar. No cost or error penalty for interpreting HTML.
    found = re.findall(r"<tr><td>(.*?)</td></tr>", raw.decode())
    rows = [s.split("</td><td>") for s in found]
    need(len(rows) == 51 and rows[0] == HEADER)
    return tsv(rows)


def watch(base, revoked):
    return {
        "until": base + 110,
        "items": [
            [f"P{i}{k}", 100000]
            for i in range(10)
            for k in range(4)
            if k != 3 or i not in revoked
        ],
    }


def times(fmt, base, rows):
    if fmt.startswith("plain"):
        return list(range(base + int(fmt[-1]), base + 100, 10))
    if fmt == "fast":
        return list(range(base, base + 100))
    step = base - 1
    consent = agent.private(agent.encode(watch(base, set())).encode())
    starts = []
    for _ in range(21):
        s = agent.status(rows, consent, step)
        if s["review"]:
            starts.append(step)
        if s["next"] == consent[0]:
            break
        need(s["next"] > step)
        step = s["next"]
    return starts


class Reader:
    def __init__(self, root, fmt, base):
        d = root / fmt
        d.mkdir()
        self.base, self.fmt, self.revoked = base, fmt, set()
        self.local = agent.Local(d / "products.tsv", d / "watch.json")
        self.db = d / "ledger.sqlite"
        self.control()
        first = export(fmt, base, base - 1)
        self.local.seller.write_bytes(read(fmt, first))
        initial = json.loads(self.local.read())
        need(initial["state"] == "watching" and initial["review"] == [])
        self.schedule = times(fmt, base, self.local.cache[0])
        self.record = {"initial": len(first), "calls": []}

    def control(self):
        self.local.owner.write_text(
            agent.encode(watch(self.base, self.revoked)), encoding="ascii"
        )

    def poll(self, t):
        at = guard.millis()
        raw = export(self.fmt, self.base, at // 1000)
        self.local.seller.write_bytes(read(self.fmt, raw))
        state = json.loads(self.local.read())
        need(state["state"] == "watching")
        block = (t - self.base) // 10
        # A separate synthetic cart snapshot is read at every wake, including misses.
        seen = guard.millis()
        on = seen // 1000 == self.base + 10 * block + OFFSETS[block]
        cart = {
            f"P{block}{k}": [(100000 if on else 125000) + int(k == 1), k != 2]
            for k in range(4)
        }
        clients = watch(self.base, self.revoked)["items"]
        if state["review"]:
            self.revoked.add(block)
            self.control()
        audit = {
            "t": t,
            "at": at,
            "bytes": len(raw),
            "seen": seen,
            "cart": cart,
            "decisions": [],
        }
        self.record["calls"].append(audit)
        card = None
        for slot, key, expiry in state["review"]:
            sku = clients[slot - 1][0]
            total, stock = cart[sku]
            q = {
                "slot": slot,
                "key": key,
                "id": sku,
                "total": total,
                "stock": stock,
                "seen": seen,
                "expires": expiry * 1000,
            }
            try:
                outcome = guard.claim(self.local, self.db, q)
            except ValueError:
                audit["decisions"].append([sku, "hold"])
                continue
            again = guard.claim(
                agent.Local(self.local.seller, self.local.owner), self.db, q
            )
            audit["decisions"].append([sku, outcome["action"], again["action"]])
            need(
                card is None
                and outcome["action"] == "show"
                and again["action"] == "skip"
            )
            card = {"id": sku, "total": outcome["total"], "until": outcome["before_ms"]}
        audit["done"] = guard.millis()
        return card


def run(p, root):
    engine = json.loads(p.stdout.readline())
    base = agent.now() + 3
    readers = [Reader(root, f, base) for f in LABELS]
    need(agent.now() < base)
    for t in range(base, base + 100):
        time.sleep(max(0, t - time.time() + 0.005))
        cards = [None] * len(readers)
        for j in range(len(readers)):
            i = (j + t - base) % len(readers)
            if t in readers[i].schedule:
                cards[i] = readers[i].poll(t)
        if any(cards):
            print(agent.encode(cards), file=p.stdin, flush=True)
            frames = json.loads(p.stdout.readline())
            for r, frame in zip(readers, frames, strict=True):
                if frame:
                    r.record["calls"][-1]["frame"] = frame
    return {
        "sources": sources(),
        "engine": engine,
        "base": base,
        "readers": {r.fmt: r.record for r in readers},
    }


def main():
    with (
        tempfile.TemporaryDirectory() as d,
        subprocess.Popen(
            ["node", str(SCREEN)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf8",
        ) as p,
    ):
        try:
            doc = run(p, Path(d))
        finally:
            p.stdin.close()
        need(p.wait(timeout=10) == 0)
    print(json.dumps(doc, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

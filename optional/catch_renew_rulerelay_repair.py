"""A second physical run with the same gaps and an independent shared file."""

import tempfile
import time
from pathlib import Path

from tools import offerwatch_renew_rulerelay_local as local

from . import catch_renew_rulerelay as m
from .catch_renew_rulerelay import need, plug, qp

DATA = m.DATA.with_name("catch-renew-rulerelay-repair.json")
NAMES = (
    "full",
    "hold",
    "fast",
    "slow",
    "paced",
    "quiet",
    "expiry",
    "always",
    "both",
    "old",
)
MODES = {"full": "hold", "both": "quiet", "old": "quiet"}


class Accounts:
    def __init__(self, folder=None, shift=0, budget=30):
        self.file = Path(folder) / "schedule.json" if folder else None
        self.readers = {
            k: local.Reader(m.CHANNEL, MODES.get(k, k), budget=budget, duration=151000)
            for k in NAMES
        }
        self.rev = dict.fromkeys(NAMES, 0)
        self.cost = {k: [0, 0, 0, 0] for k in NAMES}
        self.memory = None
        self.copy = None
        self.shift = shift

    def choose(self, t, now, packet):
        if packet:
            if self.file:
                local.replace(self.file, packet)
            self.memory = qp.encode(packet) + b"\n"
        chosen = {}
        blocked = t >= 0 and (
            t in m.fb.HIDDEN
            or any(a <= (t - self.shift) % 150 < b for a, b in m.OUTAGES)
        )
        statuses = {}
        if packet and not blocked:
            self.copy = self.memory
        for k, reader in self.readers.items():
            msg = packet if k == "full" or k != "always" and not blocked else None
            if msg:
                self.cost[k][0] += 1
                self.cost[k][1] += len(qp.encode(msg))

            def get(key=k):
                if key == "both":
                    return b""
                if key == "old":
                    return self.copy or b""
                return local.local(self.file) if self.file else self.memory

            status = reader.step(now, msg, get)
            self.cost[k][2] += int(status["peek"])
            self.cost[k][3] += status["bytes"]
            if status["why"]:
                chosen[k] = status["why"]
                self.rev[k] += 1
            statuses[k] = status
        return chosen, statuses


def capture():
    m.DIR.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=m.DIR) as folder:
        data = m.capture(Accounts(folder))
    data["local"] = plug.sha(Path(local.__file__).read_bytes())
    return data


def score(data):
    need(data["local"] == plug.sha(Path(local.__file__).read_bytes()))
    return m.score(data, Accounts())


def keep():
    data = capture()
    path = m.DIR / ("repair-" + str(time.time_ns()) + ".json")
    with path.open("xb") as f:
        f.write(qp.encode(data) + b"\n")
    print(path.name, plug.sha(path.read_bytes()), flush=True)


def compare(data):
    """Shift only the loss pattern and count opportunities, not additional displays."""
    import statistics

    from .catch_renew_rulerelay_loss import extract

    trace = extract(data)
    matrix = {k: [] for k in NAMES}
    for j in range(150):
        a = Accounts(shift=j)
        hits = dict.fromkeys(NAMES, 0)
        low = dict.fromkeys(NAMES)
        for t, now, p, amount, entry in trace:
            selected, _ = a.choose(t, now, p)
            for name in selected:
                if amount <= 280000 and low[name] is False:
                    need(entry is not None)
                    hits[name] += 1
                low[name] = amount <= 280000
        for name in NAMES:
            if j == 0:
                need(a.cost[name] == data["cost"][name])
                need(hits[name] == sum(name in r["show"] for r in data["records"]))
            matrix[name].append([hits[name], a.rev[name] - 1, a.cost[name][2]])
    out = {}
    for k, v in matrix.items():
        matched = list(zip(v, matrix["hold"], strict=True))
        scores, checks, files = zip(*v, strict=True)
        out[k] = {
            "range": [min(scores), max(scores)],
            "avg": [round(statistics.mean(col), 4) for col in (scores, checks, files)],
            "wins": sum(b[0] > h[0] for b, h in matched),
            "losses": sum(b[0] < h[0] for b, h in matched),
            "perfect": scores.count(13),
            "records": v,
        }
    return out


def short(summary):
    return {
        k: {u: v for u, v in row.items() if u != "records"}
        for k, row in summary.items()
    }


PIN = "ba9e9e08b1a657e81629aa78b6f087705680dad631e120eece5e8c7bb6cea2e5"
OUT = m.ROOT / "results/catch-renew-rulerelay-repair.json"


def frozen():
    import json

    raw = DATA.read_bytes()
    need(plug.sha(raw) == PIN)
    return json.loads(raw)


if __name__ == "__main__":
    import json
    import sys

    need(sys.argv[1:] in ([], ["--live"]))
    data = capture() if sys.argv[1:] else frozen()
    result = score(data)
    print(
        json.dumps(
            {k: [v["reads"], len(v["hits"]), v["missed"]] for k, v in result.items()}
        )
    )
    summary = compare(data)
    if not sys.argv[1:]:
        need(summary == json.loads(OUT.read_bytes()))
    print(json.dumps(short(summary)))

"""Finite public price markers. Only the evaluator may see interest and opportunity ends."""

from collections import Counter
from functools import cache
from hashlib import blake2s, sha256

from . import catch_renew_firstbadge_keep_source as panel
from . import catch_renew_firstwire_trace as source

ROOT = source.d.ROOT
PLAN = ROOT / "research/catch-renew-firstknock-scale-plan.ko.md"
END = source.END - source.T
STEPS = (300, 150)
GROUPS = (8, 64, 512, 4096)
MODULO = -64
ALL = (*GROUPS, MODULO)
TAILS = (1, 4, 16, 64)
CLIENTS = 1024
MODES = ("both", "down")
TYPES = ("short", "long")
need = source.need


@cache
def key(item):
    # Separate bits for the simulated agent and the public partition.
    x = int.from_bytes(blake2s(str(item).encode(), digest_size=4).digest(), "big")
    return x // CLIENTS, x % CLIENTS


def masks(indices):
    result = 0
    for i in indices:
        result |= 1 << i
    return result


class Active:
    """A bit for every non-empty private shard, so false wakes are counted exactly."""

    def __init__(self):
        self.items = set()
        self.sizes = [0] * CLIENTS
        self.clients = 0
        self.groups = {b: [0] * abs(b) for b in ALL}
        self.groups_live = {b: [0] * abs(b) for b in ALL}
        self.per_client = {b: {} for b in ALL}
        self.peak = 0

    def change(self, item, delta):
        need(delta in (-1, 1) and (item in self.items) == (delta == -1))
        if delta > 0:
            self.items.add(item)
        else:
            self.items.remove(item)
        part, client = key(item)
        clients = self.sizes
        clients[client] += delta
        self.peak = max(self.peak, clients[client])
        need(self.peak <= 100)
        bit = 1 << client
        if clients[client] == (1 if delta > 0 else 0):
            self.clients ^= bit
        for b in ALL:
            n = item % 64 if b == MODULO else part % b
            self.groups[b][n] += delta
            pc = self.per_client[b]
            pos = n * CLIENTS + client
            amount = pc.get(pos, 0) + delta
            if amount == (1 if delta > 0 else 0):
                self.groups_live[b][n] ^= bit
            if amount:
                pc[pos] = amount
            else:
                del pc[pos]

    def match(self, b, parts):
        selected = {p % abs(b) for p in parts}
        rows = 0
        clients = 0
        for i in selected:
            rows += self.groups[b][i]
            clients |= self.groups_live[b][i]
        return rows, clients.bit_count()


def add(v, n, clients):
    v[0] += n
    v[1] += (n + 99) // 100
    v[2] += clients


class Board:
    def __init__(self):
        self.traffic = Counter()
        self.gates = {
            k: [0, 0, 0]
            for k in (
                "global",
                "ids",
                "mod64",
                *(f"g{g}" for g in GROUPS),
                *(f"k{k}" for k in TAILS),
            )
        }
        self.excess = {k: [0, 0, 0] for k in TAILS}
        self.lost = {str(k): [0, 0] for k in TAILS}
        self.score = [[0, 0] for _ in range(2)]
        self.loss = [[0, 0] for _ in range(10)]
        self.total = 0
        self.parity = [0, 0]
        self.exposed = [0, 0]
        self.pending = None
        self.recovery = [[0, 0, 0] for _ in range(10)]
        self.rollover = [0] * 10

    def update(self, index, at, step, act, changed, windows):
        n = len(changed)
        if self.pending:
            # Only one missed poll can precede each successful poll.
            phase = (index - 1) % 10
            if n:
                self.rollover[phase] += 1
                # A single overwritten interval mask cannot reconstruct the previous changes.
                all_read = len(act.items)
                union, _ = act.match(MODULO, self.pending | set(changed))
                self.recovery[phase][2] += all_read - union
            else:
                all_read, _ = act.match(MODULO, self.pending)
            self.recovery[phase][0] += all_read
            self.recovery[phase][1] += 1
        self.pending = set(changed) if n else None
        if not n:
            need(not windows)
            return
        names = set(changed)
        existing = names & act.items
        clients = act.clients.bit_count()
        matched = masks(key(x)[1] for x in existing).bit_count()
        total = self.traffic
        total["rounds"] += 1
        total["records"] += n
        total["unique"] += len(names)
        total["shardRounds"] += clients
        total["shardUnique"] += clients * len(names)
        total["peak"] = max(total["peak"], n)
        total["onlyOutside"] += not existing
        add(self.gates["global"], len(act.items), clients)
        add(self.gates["ids"], len(existing), matched)
        add(self.gates["mod64"], *act.match(MODULO, names))
        times = Counter(item % 64 for item in changed)
        total["multi"] += sum(x > 1 for x in times.values())
        total["nonempty"] += len(times)
        parts = [key(x)[0] for x in names]
        for b in GROUPS:
            add(self.gates[f"g{b}"], *act.match(b, parts))
        for k in TAILS:
            if n > k:
                e = self.excess[k]
                e[0] += 1
                e[1] += clients
                e[2] += len(names)
                add(self.gates[f"k{k}"], len(act.items), clients)
            else:
                add(self.gates[f"k{k}"], len(existing), matched)
        if not windows:
            return
        depth = {v: n - i for i, v in enumerate(changed)}
        for item, short, long in windows:
            self.total += 1
            need(item in names)
            if at < 0:
                continue
            for j, until in enumerate((short, long)):
                if at >= until:
                    continue
                need(item in existing)
                self.score[0][j] += 1
                self.parity[j] += times[item % 64] % 2 == 0
                self.exposed[j] += times[item % 64] > 1
                self.score[1][j] += at + 1 < until
                self.loss[index % 10][j] += at + step >= until
                for k in TAILS:
                    self.lost[str(k)][j] += depth[item] > k

    def result(self):
        return {
            "traffic": dict(self.traffic),
            "priceReads": self.gates,
            "overflow": {str(k): v for k, v in self.excess.items()},
            "missIfIgnoringOverflow": self.lost,
            "opportunities": self.total,
            "hits": self.score,
            "lostWhenSkipped": self.loss,
            "toggleMiss": self.parity,
            "multipleWrites": self.exposed,
            "restore": self.recovery,
            "overwritten": self.rollover,
        }


def cosmetics(path):
    """Drop-only flags are determined before joining to the local watch schedule."""
    ref = source.frozen()
    need(sha256(path.read_bytes()).hexdigest() == ref["sha256"])
    prices = {}
    events = []
    by_step = {s: set() for s in STEPS}
    audit = Counter()
    seen = 0
    with path.open("rb") as f:
        for line in f:
            a, k, c, d, e = line.split()
            t = int(a)
            item = int(c)
            if k == b"P":
                price = int(d)
                previous = prices.get(item, 0)
                prices[item] = price
                seen += 1
                for s in STEPS:
                    by_step[s].add((t + s - 1) // s)
                if previous and price:
                    if price > previous:
                        events.append((t, "up", item, 0, 0))
                        audit["up"] += 1
                    if price < previous:
                        audit["observedDown"] += 1
            elif k == b"D":
                need(prices[item] == int(d))
                audit["down"] += 1
                audit["boundary"] += t == 0
                events.append((t, "down", item, 0, 0))
            elif k == b"W":
                events.append((t, "target", item, t + int(d), t + int(e)))
            else:
                need(k in (b"+", b"-"))
                events.append((t, "interest", item, 1 if k == b"+" else -1, 0))
    need(
        audit["observedDown"] + audit["boundary"] == audit["down"] == ref["kinds"]["D"]
    )
    need(seen == ref["kinds"]["P"])
    return events, by_step, dict(audit)


def hongkong(folder, year):
    """First quote is a day-zero baseline. Never carry a previous price through a gap."""
    meta, panel_rows = panel.panel(folder, year)
    events = []
    audit = Counter()
    for item, (median, series) in enumerate(panel_rows, start=1):
        events.append((0, "interest", item, 1, 0))
        cap = median * 95 // 100
        for t in range(1, panel.N):
            old, price = series[t - 1 : t + 1]
            if old is None or price is None:
                audit["unknown"] += 1
            elif price != old:
                movement = "down" if price < old else "up"
                events.append((t, movement, item, 0, 0))
                audit[movement] += 1
                if price <= cap < old:
                    events.append((t, "target", item, t + 1, t + 1))
    events.sort()
    return events, {"products": meta["registered"], **audit}


def replay(events, step, end, all_ticks=None):
    act = Active()
    changed = {m: [] for m in MODES}
    windows = []
    boards = {m: Board() for m in MODES}
    deadline = 0 if all_ticks is not None else 1
    full = [0, 0, 0]
    stress = [0, 0, 0]
    ticks = 0

    def tick():
        nonlocal deadline, ticks
        index = deadline // step
        at = deadline if deadline < end else -1
        if at >= 0:
            ticks += 1
            m = act.clients.bit_count()
            add(full, len(act.items), m)
            if all_ticks is not None and index in all_ticks:
                add(stress, len(act.items), m)
        for mode in MODES:
            if at >= 0:
                boards[mode].update(index, at, step, act, changed[mode], windows)
            else:
                need(all(max(short, long) <= end for _, short, long in windows))
                boards[mode].total += len(windows)
            changed[mode].clear()
        windows.clear()
        deadline += step

    for t, kind, item, x, y in events:
        need(t <= end)
        while t > deadline:
            tick()
        if kind == "interest":
            act.change(item, x)
        elif kind == "target":
            windows.append((item, x, y))
        else:
            need(kind in ("down", "up"))
            changed["both"].append(item)
            if kind == "down":
                changed["down"].append(item)
    while deadline <= end:
        tick()
    return {
        "ticks": ticks,
        "full": full,
        "stress": stress,
        "peakShard": act.peak,
        **{m: boards[m].result() for m in MODES},
    }

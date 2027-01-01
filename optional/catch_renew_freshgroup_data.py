"""Local time and region holdouts for sharing public price checks across devices."""

import argparse
import csv
import json
from collections import Counter, defaultdict, deque
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from multiprocessing import get_context
from pathlib import Path
from random import Random
from typing import NamedTuple

from tools import offerwatch_renew_freshgroup as app

from . import catch_renew_changepass_data as data

ROOT = data.ROOT
OUT = ROOT / "results/measured/catch-renew-freshgroup-data.json"
PLAN = ROOT / "research/catch-renew-freshgroup-data-plan.ko.md"
PIN = "dd2421bd97474ab1b50eeccbc1fcf17cf38c5ef8ed77062a78e858ae5df3b10e"
US = ("us",)
OTHER = ("de", "gb", "ca", "jp")
MARKETS = {"train": US, "later": US, "regions": OTHER, "wool": ("1002",)}
DAYS = (1, 2, 4, 7)
GROUPS = (1, 4, 16, 64)
N = 64
ALL = (1 << N) - 1
H = data.HEADER
FIELDS = ("originBytes", "originCalls", "deviceBytes", "deviceCalls", "retries")
PLANS = (
    "board",
    "patch",
    "auto",
    "private",
    "cache",
    "merge",
    "bridge",
    "forecast",
    "previous",
    "oracle",
)
COUNTS = (
    "windows",
    "devices",
    "items",
    "unknown",
    "changed",
    "missingBase",
    "lost",
    "scopes",
    "anchors",
    "identical",
    "firstBytes",
    "firstSharedBytes",
    "firstSharedCalls",
    "chooseBridge",
    "bestBridge",
    "wrongChoice",
    "penalty",
    "previousWrong",
)
SCENES = (
    "one",
    "four",
    "common",
    "all",
    "old",
    "bases",
    "wake4",
    "wake16",
    "wake64",
    "boards",
    "same",
    "hot",
    "loss",
    "mixed",
    "rush",
)
LABELS = {"one": 1, "four": 4, "all": 64}


def check(ok):
    if not ok:
        raise ValueError("invalid sharing or price reconstruction")


def digital(folder, meta, regions, audit):
    path = folder / "renew-spacing" / Path(meta["path"]).name
    check(
        path.stat().st_size == meta["size"]
        and data.digest(path.read_bytes()) == meta["sha256"]
    )
    tables = {cc: {} for cc in regions}
    eligible = {cc: set() for cc in regions}
    currencies = data.steam.earlier.source.REGIONS
    with path.open("r", encoding="utf8", newline="") as source:
        reader = csv.reader(source)
        check(next(reader) == data.steam.earlier.source.HEADER)
        for key, region, currency, was, unit, rate, free in reader:
            if region not in tables:
                continue
            audit["selected"] += 1
            table = tables[region]
            sales = eligible[region]
            if key in table:
                audit["duplicate"] += 1
                table[key] = data.UNKNOWN
                sales.discard(key)
                continue
            row = data.digital_quote(
                "USD" if currency == currencies[region] else "", was, unit, rate, free
            )
            table[key] = row
            if row == data.UNKNOWN:
                audit["invalid"] += 1
            elif row[-1]:
                sales.add(key)
        audit["raw"] += reader.line_num - 1
    return tables, eligible


def sample(sequence, regions, name, index):
    """Freeze four disjoint groups using only the earliest public scan."""
    eligible = sequence[0][1]
    common = set.intersection(*(eligible[c] for c in regions))
    check(len(common) >= N * 4)
    keys = sorted(
        common, key=lambda k: sha256(f"fg/{name}/{index}/{k}".encode()).digest()
    )[: 4 * N]
    result = {}
    for cc in regions:
        for block in range(4):
            subset = keys[block * N : (block + 1) * N]
            result[cc, block] = tuple(
                tuple(rows[cc].get(k, data.UNKNOWN) for k in subset)
                for rows, _ in sequence
            )
    return result


def histories(folder, name):
    audit = data.count(("raw", "selected", "invalid", "duplicate"))
    market = name == "wool"
    files = data.entries("wool" if market else "steam")
    output = {"wool": []} if market else {"train": [], "later": [], "regions": []}
    frames = deque(maxlen=8)
    for i, meta in enumerate(files):
        if market:
            rows, sales, _ = data.wool_panel(folder, meta, audit)
            frames.append(({"1002": rows}, {"1002": sales}))
            groups = ("wool",)
        else:
            if i == 32:
                frames.clear()
            frames.append(digital(folder, meta, US if i < 32 else US + OTHER, audit))
            groups = ("train",) if i < 32 else ("later", "regions")
        if len(frames) == 8:
            for group in groups:
                output[group].append(sample(frames, MARKETS[group], group, i))
    return audit, output


def mask(indices):
    return sum(1 << i for i in indices)


class Board:
    """A concrete 64-position public scope, with all applicable earlier bases."""

    def __init__(self, frames):
        check(len(frames) == 8 and all(len(row) == N for row in frames))
        self.frames = frames
        self.head = frames[-1]
        self.unknown = mask(i for i, q in enumerate(self.head) if q == data.UNKNOWN)
        self.cache = {}
        last = [0] * N
        for t in range(1, 8):
            for i, (old, new) in enumerate(zip(frames[t - 1], frames[t], strict=True)):
                if old != new or data.UNKNOWN in (old, new):
                    last[i] = t
        self.last = last
        self.changed = {}
        self.missing = {}
        for age in DAYS:
            prior = frames[7 - age]
            self.missing[age] = mask(
                i for i, q in enumerate(prior) if q == data.UNKNOWN
            )
            signal = data.age_signal(last, 7 - age)
            self.changed[age] = signal
            # Rebuild directly from each old approval. Include changes that reversed.
            restored = tuple(
                self.head[i] if signal & (1 << i) else q for i, q in enumerate(prior)
            )
            direct = mask(
                i
                for i, q in enumerate(prior)
                if q == data.UNKNOWN or any(row[i] != q for row in frames[8 - age :])
            )
            check(restored == self.head and signal == direct)

    def price(self, kind, age=0, watch=ALL):
        key = kind, age, watch
        if key in self.cache:
            return self.cache[key]
        check(watch and watch <= ALL)
        labels = tuple(data.positions(watch))
        request = 0 if kind in ("board", "patch") else len(data.packed(watch, N))
        if kind in ("private", "patch"):
            touched = self.changed[age] & watch
            local = mask(
                pos for pos, index in enumerate(labels) if touched & (1 << index)
            )
            signal = local.to_bytes((len(labels) + 7) // 8, "little")
            payload = signal + data.selected(self.head, data.positions(touched))
        elif kind == "initial":
            payload = data.selected(self.frames[7 - age], labels)
        elif kind in ("full", "board", "bridge"):
            payload = data.selected(self.head, labels)
            if kind == "bridge":
                payload += data.pack((self.last[i] for i in labels), 3)
        else:
            raise ValueError("unknown format")
        amount = H + request + data.blob_size(payload)
        self.cache[key] = amount
        return amount


class Client(NamedTuple):
    region: str
    block: int
    tick: int
    age: int
    watch: int
    lost: bool


def clients(name, index, scenario):
    regions = MARKETS[name]
    group = index % 4
    size = LABELS.get(scenario, 16)
    seed = f"fg/user/{index}/"
    orders = []
    hot = list(range(12))
    for i in range(N):
        order = Random(seed + str(i)).sample(range(N), N)
        if scenario == "hot":
            order = hot + [k for k in order if k not in hot]
        orders.append(order)
    population = []
    for i, order in enumerate(orders):
        region = regions[0]
        block = group
        tick = 0
        age = 1
        lost = scenario == "loss" and i % 4 == 0
        if scenario == "old":
            age = 7
        elif scenario == "bases":
            age = DAYS[i % 4]
        elif scenario == "boards":
            block = (group + i) % 4
        elif scenario == "areas":
            region = regions[i % len(regions)]
        elif scenario.startswith("wake"):
            tick = i % int(scenario[4:])
        elif scenario == "same":
            order = orders[0]
        elif scenario == "mixed" or (scenario == "rush" and i % 4 == 0):
            rng = Random(f"fg/shards/{index}/{i}")
            region = rng.choice(regions)
            block = rng.randrange(4)
            tick = rng.randrange(4)
            age = rng.choice(DAYS)
        population.append(Client(region, block, tick, age, mask(order[:size]), lost))
    return population


def calibrate(windows):
    rates = {}
    boards = [Board(frames) for panel in windows for frames in panel.values()]
    for age in DAYS:
        totals = sum(b.changed[age].bit_count() for b in boards)
        rates[str(age)] = [totals, len(boards) * N]
    return rates


def choose(rates, interests):
    """Use prior change frequencies only. Assume nine raw bytes per row."""
    whole = data.union(interests.values())
    n = whole.bit_count()
    den = rates["1"][1]
    single = (H + 1 + len(data.packed(whole, N)) + 9 * n + (3 * n + 7) // 8) * den
    multiple = 0
    for age, bits in interests.items():
        k = bits.bit_count()
        num, base = rates[str(age)]
        check(base == den)
        multiple += (
            H + 1 + len(data.packed(bits, N)) + (k + 7) // 8
        ) * den + 9 * num * k
    return single < multiple


def blank():
    return {
        "counts": data.count(COUNTS),
        "methods": {m: data.count(FIELDS) for m in PLANS},
        "wire": {m: data.count(FIELDS) for m in REPLIES},
    }


def add(result, origin, up, device, down, retries):
    result["originBytes"] += origin
    result["originCalls"] += up
    result["deviceBytes"] += device
    result["deviceCalls"] += down
    result["retries"] += retries


def scope(report, board, users, rates):
    """One region, one board and one concurrent opportunity to share a fetch."""
    totals = report["counts"]
    result = report["methods"]
    count = len(users)
    totals["scopes"] += 1
    totals["devices"] += count
    interests = defaultdict(int)
    fixed = board.price("board")
    direct = cache = retry = repeat = fanout = 0
    seen = set()
    unions = 0
    per_age = Counter()
    lost = 0
    recovery_keys = set()
    for user in users:
        age = user.age
        bits = user.watch
        check(0 < bits <= ALL)
        per_age[age] += 1
        interests[age] |= bits
        totals["items"] += bits.bit_count()
        totals["unknown"] += (bits & board.unknown).bit_count()
        totals["changed"] += (bits & board.changed[age]).bit_count()
        totals["missingBase"] += (bits & board.missing[age]).bit_count()
        totals["firstBytes"] += board.price("initial", age, bits)
        reply = board.price("private", age, bits)
        direct += reply
        if (age, bits) not in seen:
            cache += reply
            seen.add((age, bits))
        if user.lost:
            lost += 1
            current = board.price("full", 0, bits)
            retry += current
            if bits not in recovery_keys:
                repeat += current
                recovery_keys.add(bits)
            unions |= bits
    totals["lost"] += lost
    totals["identical"] += len(seen)
    totals["anchors"] += len(interests)
    totals["firstSharedCalls"] += len(interests)
    totals["firstSharedBytes"] += sum(
        board.price("initial", a, m) for a, m in interests.items()
    )
    add(result["board"], fixed, 1, count * fixed, count, 0)
    add(
        result["private"],
        direct + retry,
        count + lost,
        direct + retry,
        count + lost,
        lost,
    )
    add(
        result["cache"],
        cache + repeat,
        len(seen) + len(recovery_keys),
        direct + retry,
        count + lost,
        lost,
    )
    patch = selected = out = selected_out = selected_lost = 0
    for age, amount in per_age.items():
        delta = board.price("patch", age)
        patch += delta
        out += delta * amount
        selected += min(fixed, delta)
        selected_out += min(fixed, delta) * amount
        if delta < fixed:
            selected_lost += sum(u.lost and u.age == age for u in users)
    add(
        result["patch"],
        patch + fixed * bool(lost),
        len(interests) + bool(lost),
        out + fixed * lost,
        count + lost,
        lost,
    )
    # If a complete board was sent for any base, the common gateway can reuse it.
    has_board = any(board.price("patch", age) >= fixed for age in interests)
    reload = bool(selected_lost) and not has_board
    add(
        result["auto"],
        selected + fixed * reload,
        len(interests) + reload,
        selected_out + fixed * selected_lost,
        count + selected_lost,
        selected_lost,
    )
    union = data.union(interests.values())
    merge = sum(board.price("private", a, m) for a, m in interests.items())
    if lost:
        merge += board.price("full", 0, unions)
    single = board.price("bridge", 0, union)
    prefer = choose(rates, interests)
    guided = prefer_previous(board, interests)
    best = single < merge
    totals["previousWrong"] += int(guided != best and single != merge)
    totals["chooseBridge"] += prefer
    totals["bestBridge"] += best
    totals["wrongChoice"] += int(prefer != best and single != merge)
    totals["penalty"] += (single if prefer else merge) - min(single, merge)
    fanout = direct + retry
    for plan, use_single in (
        ("bridge", True),
        ("merge", False),
        ("forecast", prefer),
        ("previous", guided),
        ("oracle", best),
    ):
        add(
            result[plan],
            single if use_single else merge,
            1 if use_single else len(interests) + bool(lost),
            fanout,
            count + lost,
            lost,
        )


def partition(users, size):
    check(size in GROUPS and len(users) == N)
    for start in range(0, N, size):
        groups = defaultdict(list)
        for u in users[start : start + size]:
            groups[u.region, u.block, u.tick].append(u)
        yield from groups.values()


def assess(name, windows, rates):
    scenes = SCENES + (("areas",) if len(MARKETS[name]) > 1 else ())
    results = {scene: {str(size): blank() for size in GROUPS} for scene in scenes}
    for index, frame in enumerate(windows):
        boards = {key: Board(rows) for key, rows in frame.items()}
        replays = {key: Wire(rows, *key) for key, rows in frame.items()}
        for scene in scenes:
            users = clients(name, index, scene)
            for size in GROUPS:
                report = results[scene][str(size)]
                report["counts"]["windows"] += 1
                for part in partition(users, size):
                    u = part[0]
                    scope(report, boards[u.region, u.block], part, rates)
                    wire(report["wire"], replays[u.region, u.block], part)
    return results


def sources():
    text = Path(__file__).read_bytes()
    tag = f'PIN = "{PIN}"'.encode()
    check(text.count(tag) == 1)
    return {
        "script": data.digest(text.replace(tag, b"PIN = " + b'""')),
        "plan": data.digest(PLAN.read_bytes()),
        "extension": data.digest(
            PLAN.with_name("catch-renew-freshgroup-data-extension.ko.md").read_bytes()
        ),
        "readers": {
            m.__name__: data.digest(Path(m.__file__).read_bytes())
            for m in (data, data.wool, data.steam, data.steam.earlier.source)
        },
        "inputs": {name: data.sources()[name] for name in ("wool", "steam")},
        "changes": "Disjoint training and later US time windows, DE GB CA JP regions, Woolworths 1002. Public quote sharing, recovery and byte accounting only.",
    }


def raw(folder):
    with ProcessPoolExecutor(max_workers=4, mp_context=get_context("spawn")) as pool:
        jobs = {
            name: pool.submit(histories, folder, name) for name in ("steam", "wool")
        }
        traces = {}
        audits = {}
        for name, job in jobs.items():
            audits[name], panels = job.result()
            traces.update(panels)
        rates = calibrate(traces["train"])
        pending = {
            name: pool.submit(assess, name, windows, rates)
            for name, windows in traces.items()
        }
        outcomes = {key: job.result() for key, job in pending.items()}
    return {"sources": sources(), "audit": audits, "rates": rates, "panels": outcomes}


def prefer_previous(board, interests):
    # Substitute the most recent previously known scan for the as-yet unseen one.
    if not hasattr(board, "past"):
        board.past = Board(board.frames[:7] + board.frames[6:7])
    previous = board.past
    multiple = sum(
        previous.price("private", age, bits) for age, bits in interests.items()
    )
    return previous.price("bridge", 0, data.union(interests.values())) < multiple


REPLIES = (
    "initial",
    "board",
    "edits",
    "auto",
    "relay",
    "individualInitial",
    "cachedInitial",
    "individual",
    "cached",
)


def amount(value, wool):
    if value == data.UNKNOWN:
        return None
    if wool:
        flags = value[-1]
        if not (flags & 2 and flags & 12 and not flags & 48):
            return None
    return int.from_bytes(value[:4], "little") or None


class Wire:
    """Apply the tool codec to synthetic local integer totals. No store calls."""

    def __init__(self, frames, region, block):
        self.rows = [tuple(amount(v, region == "1002") for v in row) for row in frames]
        self.region = region
        self.block = f"s{block}"
        self.codes = tuple(f"p{k:02d}" for k in range(N))
        self.sizes = {}

    def sizes_for(self, age, watch=ALL, private=False):
        key = age, watch, private
        if key in self.sizes:
            return self.sizes[key]
        indices = tuple(data.positions(watch))
        market = app.Market(
            "local",
            self.region,
            self.block,
            tuple(self.codes[i] for i in indices),
            1800001000000,
        )

        def build(t):
            return app.Quote(
                market,
                t + 1,
                1800000000000 + t * 1000,
                tuple(self.rows[t][i] for i in indices),
            )

        prior = build(7 - age)
        current = build(7)
        start = app.payload(prior)
        check(app.receive(market, start, now=prior.at) == prior)
        full = app.payload(current, prior, compact=False)
        choice = app.payload(current, prior)
        edits = [
            [i, b]
            for i, (a, b) in enumerate(zip(prior.totals, current.totals, strict=True))
            if a != b
        ]
        patch = app.pack(
            [
                market.identity(),
                current.revision,
                current.at,
                "edit",
                prior.revision,
                edits,
                current.tag(),
            ]
        )
        check(choice == (patch if len(patch) < len(full) else full))
        for body in (full, patch):
            check(app.receive(market, body, prior, now=current.at) == current)
        # Corrupt a saved total. The full answer still reconstructs, edits must fail.
        corrupt = (
            current.totals[0]
            if prior.totals[0] != current.totals[0]
            else (1 if prior.totals[0] != 1 else 2)
        )
        bad = app.Quote(market, prior.revision, prior.at, (corrupt, *prior.totals[1:]))
        check(app.receive(market, full, bad, now=current.at) == current)
        try:
            app.receive(market, patch, bad, now=current.at)
        except ValueError:
            pass
        else:
            raise ValueError("accepted a corrupted approval")
        extra = 8 if private else 0
        sizes = tuple(H + extra + len(blob) for blob in (start, full, patch))
        self.sizes[key] = sizes
        return sizes


def wire(result, codec, users):
    """One shared full read can feed different device deltas at a trusted relay."""
    starts = Counter()
    edits = Counter()
    chosen = Counter()
    ids = set()
    corrupt = set()
    cached_initial = coalesced = single = single_initial = attempts = 0
    opening = forced = auto = bad = auto_bad = 0
    for user in users:
        age = user.age
        start, whole, delta = codec.sizes_for(age)
        starts[age] = start
        edits[age] = delta
        chosen[age] = min(delta, whole)
        opening += start
        forced += delta
        auto += chosen[age]
        bad += user.lost
        auto_bad += int(user.lost and delta < whole)
        initial, full, part = codec.sizes_for(age, user.watch, True)
        single_initial += initial
        answer = min(full, part)
        single += answer
        if (age, user.watch) not in ids:
            cached_initial += initial
            coalesced += answer
            ids.add((age, user.watch))
        if user.lost and part < full:
            single += full
            attempts += 1
            if user.watch not in corrupt:
                corrupt.add(user.watch)
                coalesced += full
    n = len(users)
    bases = len(starts)
    add(result["initial"], sum(starts.values()), bases, opening, n, 0)
    add(result["board"], whole, 1, whole * n, n, 0)
    add(
        result["edits"],
        sum(edits.values()) + whole * bool(bad),
        bases + bool(bad),
        forced + bad * whole,
        n + bad,
        bad,
    )
    retry = bool(auto_bad) and whole not in chosen.values()
    add(
        result["auto"],
        sum(chosen.values()) + whole * retry,
        bases + retry,
        auto + whole * auto_bad,
        n + auto_bad,
        auto_bad,
    )
    add(result["relay"], whole, 1, auto + whole * auto_bad, n + auto_bad, auto_bad)
    add(result["individualInitial"], single_initial, n, single_initial, n, 0)
    add(result["cachedInitial"], cached_initial, len(ids), single_initial, n, 0)
    add(result["individual"], single, n + attempts, single, n + attempts, attempts)
    add(
        result["cached"],
        coalesced,
        len(ids) + len(corrupt),
        single,
        n + attempts,
        attempts,
    )


def verify_case(row, scene, size, windows):
    check(set(row) == {"counts", "methods", "wire"})
    c = row["counts"]
    methods = row["methods"]
    wire = row["wire"]
    check(
        set(c) == set(COUNTS)
        and set(methods) == set(PLANS)
        and set(wire) == set(REPLIES)
    )
    n = N * windows
    check(c["windows"] == windows and c["devices"] == n)
    check(c["items"] == n * LABELS.get(scene, 16))
    check(max(c["unknown"], c["missingBase"]) <= c["changed"] <= c["items"])
    check(c["lost"] == (n // 4 if scene == "loss" else 0))
    check(n // size <= c["scopes"] <= c["anchors"] <= c["identical"] <= n)
    check(c["firstSharedCalls"] == c["anchors"])
    check(c["firstBytes"] >= n * H and c["firstSharedBytes"] >= c["anchors"] * H)
    if scene == "bases":
        check(c["scopes"] == n // size and c["anchors"] == min(n, 4 * n // size))
    if scene.startswith("wake"):
        check(c["scopes"] == min(n, int(scene[4:]) * n // size))
    if scene in ("same", "all"):
        check(c["identical"] == c["scopes"])
    if scene in ("common", "all", "same", "old", "one", "four", "hot", "loss"):
        check(c["scopes"] == c["anchors"] == n // size)
    for field in ("chooseBridge", "bestBridge", "wrongChoice", "previousWrong"):
        check(c[field] <= c["scopes"])
    for collection in (methods, wire):
        for metric in collection.values():
            check(set(metric) == set(FIELDS))
            check(metric["deviceCalls"] == n + metric["retries"])
            check(metric["retries"] <= c["lost"])
            check(metric["deviceBytes"] >= H * metric["deviceCalls"])
            check(metric["originBytes"] >= H * metric["originCalls"])
            check(c["scopes"] <= metric["originCalls"] <= metric["deviceCalls"])
        check(collection["board"]["originCalls"] == c["scopes"])
        check(collection["auto"]["originCalls"] >= c["anchors"])
    check(methods["private"]["originBytes"] == methods["private"]["deviceBytes"])
    check(methods["private"]["originCalls"] == methods["private"]["deviceCalls"])
    check(methods["cache"]["originBytes"] <= methods["private"]["originBytes"])
    check(methods["cache"]["originCalls"] >= c["identical"])
    check(methods["merge"]["originCalls"] >= c["anchors"])
    check(methods["bridge"]["originCalls"] == c["scopes"])
    check(
        methods["forecast"]["originBytes"] - methods["oracle"]["originBytes"]
        == c["penalty"]
    )
    for key in ("merge", "bridge", "forecast", "previous", "oracle"):
        check(methods[key]["deviceBytes"] == methods["private"]["deviceBytes"])
        check(methods[key]["originBytes"] >= methods["oracle"]["originBytes"])
    check(wire["initial"]["originCalls"] == c["anchors"])
    check(wire["cachedInitial"]["originCalls"] == c["identical"])
    check(wire["cached"]["originCalls"] >= c["identical"])
    check(wire["relay"]["originCalls"] == c["scopes"])
    check(wire["board"]["originBytes"] == wire["relay"]["originBytes"])
    check(wire["auto"]["deviceBytes"] == wire["relay"]["deviceBytes"])
    check(wire["auto"]["deviceBytes"] <= wire["edits"]["deviceBytes"])
    check(wire["cached"]["originBytes"] <= wire["individual"]["originBytes"])
    check(
        wire["cachedInitial"]["originBytes"] <= wire["individualInitial"]["originBytes"]
    )
    for key, alt in (("individual", "cached"), ("individualInitial", "cachedInitial")):
        check(
            wire[key]["deviceBytes"]
            == wire[alt]["deviceBytes"]
            == wire[key]["originBytes"]
        )
    if scene != "loss":
        check(wire["auto"]["deviceBytes"] <= wire["board"]["deviceBytes"])
        check(wire["auto"]["originCalls"] == c["anchors"])


def verify(doc):
    check(set(doc) == {"audit", "sources", "panels", "rates"})
    check(doc["sources"] == sources())
    for field in ("audit", "panels"):
        data.natural(doc[field])
    check(set(doc["audit"]) == {"wool", "steam"})
    for audit in doc["audit"].values():
        check(
            audit["raw"] >= audit["selected"] >= audit["duplicate"] + audit["invalid"]
        )
    rates = doc["rates"]
    check(set(rates) == set(map(str, DAYS)))
    prior = 0
    for d in DAYS:
        num, den = rates[str(d)]
        check(
            type(num) is int and type(den) is int and prior <= num <= den == 25 * 4 * N
        )
        prior = num
    check(set(doc["panels"]) == set(MARKETS))
    for name, panel in doc["panels"].items():
        expected = {"train": 25, "later": 27, "regions": 27, "wool": 15}[name]
        check(set(panel) == set(SCENES) | ({"areas"} if name == "regions" else set()))
        for scene, cohorts in panel.items():
            check(set(cohorts) == set(map(str, GROUPS)))
            for size in GROUPS:
                row = cohorts[str(size)]
                verify_case(row, scene, size, expected)
                for kind in ("methods", "wire"):
                    for key, metrics in row[kind].items():
                        check(
                            metrics["deviceBytes"]
                            == cohorts["1"][kind][key]["deviceBytes"]
                        )


def read():
    raw = OUT.read_bytes()
    check(data.digest(raw) == PIN)
    doc = json.loads(raw)
    verify(doc)
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Compare archive replay in Python 3.14 against the pinned measurement",
    )
    parser.add_argument("--archives", type=Path, default=ROOT / "artifacts")
    args = parser.parse_args()
    doc = read()
    if args.raw:
        check(doc == raw(args.archives))
    result = {}
    for group, scene in (("later", "common"), ("regions", "mixed"), ("wool", "bases")):
        row = doc["panels"][group][scene]["64"]
        wire = row["wire"]
        result[group] = {
            "clients": row["counts"]["devices"],
            "scopes": row["counts"]["scopes"],
            "bases": row["counts"]["anchors"],
            "publicOrigin": wire["auto"]["originBytes"]
            + wire["initial"]["originBytes"],
            "privateOrigin": wire["individual"]["originBytes"]
            + wire["individualInitial"]["originBytes"],
            "publicDevice": wire["auto"]["deviceBytes"]
            + wire["initial"]["deviceBytes"],
        }
    print(
        json.dumps(
            {
                "verified": "aggregate+raw" if args.raw else "aggregate",
                "samples": result,
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()

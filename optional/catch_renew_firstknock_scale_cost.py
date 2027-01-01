"""Application-only cost arithmetic, no claim about headers, TCP, caches or final carts."""

from . import catch_renew_firstknock_scale_replay as sim

need = sim.need
HEADER = 32
SIZES = {
    "global": 28,
    "mod64": 516,
    "or64": 24,
    **{f"g{b}": 8 * b + 4 for b in sim.GROUPS},
    **{f"k{k}": 8 + 4 * k for k in sim.TAILS},
}


def model(v, mode, split):
    """Every nonempty partition polls the same public signal, then batches up to 100 prices."""
    need(v["peakShard"] <= 100 and type(split) is bool)
    q = v[mode]
    t = q["traffic"]
    periods = v["ticks"]
    audience = v["full"][2] // periods if split else 1
    need(v["full"][2] % periods == 0)
    need(t["shardRounds"] * periods == v["full"][2] * t["rounds"])
    need(t["shardUnique"] * periods == v["full"][2] * t["unique"])
    phases = periods * audience
    updates = t["rounds"] * audience
    matched = q["priceReads"]["ids"]
    read_slot = 2 if split else 1
    out = {}

    def account(label, read, sends, cold, warm, extra=0):
        n = read[0]
        requests = read[read_slot]
        cost = (sends + requests + extra) * HEADER + 12 * n
        need(cold >= warm and requests <= n)
        out[label] = {
            "markerRequests": sends,
            "repairs": extra,
            "priceRequests": requests,
            "productReads": n,
            "allBytes": cost + cold,
            "conditionalBytes": cost + warm,
            "emptyShardChecks": requests - matched[2] if split and n else None,
            "unaffectedProductReads": n - matched[0] if n else None,
        }

    account("baseline", v["full"], 0, 0, 0)
    for gate, size in SIZES.items():
        reads = q["priceReads"]["mod64" if gate == "or64" else gate]
        account(gate, reads, phases, phases * size, updates * size)
    for gate, record in (("ids", 4), ("prices", 8)):
        payload = t["unique"] * record * audience
        reads = matched if gate == "ids" else (0, 0, 0)
        account(gate, reads, phases, payload + phases * 8, payload + updates * 8)
    for k, summary in q["overflow"].items():
        rounds, shards, distinct = summary
        need(shards * periods == rounds * v["full"][2])
        bytes_needed = (8 * rounds + 4 * distinct) * audience
        extra = rounds * audience
        file_size = SIZES["k" + k]
        account(
            f"repair{k}",
            matched,
            phases,
            phases * file_size + bytes_needed,
            updates * file_size + bytes_needed,
            extra,
        )
    return out


def breakeven(table):
    """Price response bytes at which a 64-vector costs less, assuming linear per-item cost."""
    g = table["global"]
    m = table["mod64"]
    saved = g["productReads"] - m["productReads"]
    need(saved > 0)
    thresholds = []
    for k in ("allBytes", "conditionalBytes"):
        diff = m[k] - g[k] + saved * 12
        thresholds.append(max(0, diff // saved + 1))
    return thresholds


def summary(v):
    reports = {}
    for mode in sim.MODES:
        cases = {}
        for name, split in (("pooled", False), ("split", True)):
            rows = model(v, mode, split)
            cases[name] = {"byMethod": rows, "crossover": breakeven(rows)}
        reports[mode] = cases
    return reports

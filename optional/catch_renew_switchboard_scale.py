"""Check and aggregate synthetic loopback observation records without opening sockets."""

import hashlib
import json
from pathlib import Path

from tools.offerwatch_renew_watchlist import require, unique

ROOT = Path(__file__).resolve().parents[1]
SIZES = (1, 8, 32, 128)
METHODS = {"direct": 0, "shared": 0, "sse80": 0.08, "sse5": 0.005}
REPEATS = 4
NAME = "catch-renew-switchboard-scale.json"
RECORDED = ROOT / "results" / "measured" / NAME
REPORT = ROOT / "results" / NAME
IDLE = RECORDED.with_name("catch-renew-switchboard-scale-idle.json")


def fingerprints():
    paths = (
        "optional/catch_renew_switchboard_scale_live.py",
        "optional/catch_renew_switchboard_scale_run.sh",
        "research/catch-renew-switchboard-scale-plan.ko.md",
        "tools/offerwatch_renew_switchboard_server.py",
        "tools/offerwatch_renew_bulletin.py",
        "tools/offerwatch_renew_watchlist.py",
    )
    return {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in paths}


def schedule():
    names = list(METHODS)
    for repeat in range(REPEATS):
        for j, size in enumerate(SIZES):
            for i in range(len(names)):
                yield names[(repeat + i + j) % len(names)], size


def positive(value):
    require(type(value) is int and value > 0)
    return value


def validate(
    phase, count, revision, *, stream=True, first=False, wide=False, burst=False
):
    times, frames = phase["us"], phase["frames"]
    require(len(times) == len(frames) == count)
    for t, values in zip(times, frames, strict=True):
        positive(t)
        require(values and all(type(v) is int for v in values))
        require(values[-1] == revision)
        if burst:
            require(values == sorted(values) and values[0] >= 1)
        else:
            require(values == [revision])
    # All synthetic prices are five digits, all timestamps ten. SSE adds 8 bytes.
    expected = sum(map(len, frames)) * ((64844 if wide else 119) + (8 if stream else 0))
    extra = positive(phase["received_bytes"]) - expected
    if stream:
        require(extra >= 0 and extra % len(b": keepalive\n\n") == 0)
        require(phase["received_headers"] == (230 * count if first else 0))
    else:
        require(extra == 0 and phase["received_headers"] == 116 * count)


def timing(times):
    ordered = sorted(times)
    n = len(ordered)
    return {
        "deliveries": n,
        "within50ms": sum(v <= 50_000 for v in ordered),
        "within250ms": sum(v <= 250_000 for v in ordered),
        "p50us": ordered[(n - 1) // 2],
        "p95us": ordered[(95 * n - 1) // 100],
        "maxUs": ordered[-1],
    }


def stats(phases, method):
    origin = sum(p["origin_headers"] + p["origin_bytes"] for p in phases)
    receiver = sum(p["received_headers"] + p["received_bytes"] for p in phases)
    return {
        "reads": sum(p["reads"] for p in phases),
        "originBody": sum(p["origin_bytes"] for p in phases),
        "originResponse": origin,
        "clientBody": sum(p["received_bytes"] for p in phases),
        "clientResponse": receiver,
        "allResponse": receiver if method == "direct" else receiver + origin,
        **timing([v for p in phases for v in p["us"]]),
    }


def derive(data):
    # The acquisition module imports these settings from this verifier.
    require(METHODS == {"direct": 0, "shared": 0, "sse80": 0.08, "sse5": 0.005})
    require(
        data["dataset"] == "synthetic-loopback-v1" and data["source"] == fingerprints()
    )
    phases = {}
    for trial, (method, n) in zip(data["trials"], schedule(), strict=True):
        require(trial["method"] == method and trial["count"] == n)
        require(len(trial["phases"]) == 7)
        sse = method.startswith("sse")
        for i, p in enumerate(trial["phases"]):
            reads = positive(p["reads"])
            if method == "direct":
                require(reads == n)
            elif sse and i == 0:
                require(reads <= n)
            else:
                require(reads == 1)
            require(
                p["origin_bytes"] == 119 * reads and p["origin_headers"] == 116 * reads
            )
            validate(p, n, i, stream=sse, first=i == 0)
            phases.setdefault((method, n, "open" if i == 0 else "change"), []).append(p)

    reconnect = data["reconnect"]
    validate(reconnect["offline"], 7, 1)
    validate(reconnect["joined"], 1, 1, first=True)
    burst = reconnect["burst"]
    validate(burst, 8, 21, burst=True)
    require(positive(reconnect["span_us"]) <= min(burst["us"]))
    blocked = data["blocked"]
    require(len(blocked) == 65)
    for i, p in enumerate(blocked):
        validate(p, 8, i, wide=True, first=i == 0)
    connections = [p["connected"] for p in blocked]
    require(
        set(connections) == {8, 9} and connections == sorted(connections, reverse=True)
    )
    return {
        "dataset": data["dataset"],
        "python": data["python"],
        "repeats": REPEATS,
        "sizes": {
            str(n): {
                method: {
                    k: stats(phases[method, n, k], method) for k in ("open", "change")
                }
                for method in METHODS
            }
            for n in SIZES
        },
        "resumeUs": reconnect["joined"]["us"][0],
        "burst": {
            "changes": 20,
            "clients": 8,
            "reads": positive(reconnect["burst_reads"]),
            "spanUs": reconnect["span_us"],
            "priorDuplicates": sum(f.count(1) for f in burst["frames"]),
            "observedChanges": sum(len(set(f) - {1}) for f in burst["frames"]),
            "lastChange": timing([t - reconnect["span_us"] for t in burst["us"]]),
        },
        "slow": {
            "rows": 1000,
            "frames": len(blocked),
            "firstWithoutStalled": connections.index(8) + 1,
            **timing([t for p in blocked for t in p["us"]]),
        },
    }


PIN = "babe5635197293afd21a5cac32d66447da68fd73d8c4bd0618ba5537a2542046"
IDLE_PIN = "de8d185eba120aaaa0b7a599a5064618722056f94eb59b8bd0ed55e458844958"
PILOT_PIN = "819f62cb612ddd2c9fd5d91b6b0f5c658cd376b3375eaca4bccb5daa56b19b83"
PILOT = RECORDED.with_name("catch-renew-switchboard-scale-idle-pilot.json")


def idle(data, *, pilot=False):
    intervals = [0, 2, 15] if pilot else [0, 2, 15, 25]
    gap = 21 if pilot else 51
    pins = fingerprints()
    for suffix in (".py", "_run.sh"):
        name = "optional/catch_renew_switchboard_scale_idle" + suffix
        source = (ROOT / name).read_bytes()
        if pilot and suffix == ".py":
            # Restore the original pilot's two parameters to check its source hash.
            source = (
                source.replace(b"51 seconds", b"21 seconds")
                .replace(b"sleep(51)", b"sleep(21)")
                .replace(b"0, 2, 15, 25", b"0, 2, 15")
            )
        pins[name] = hashlib.sha256(source).hexdigest()
    require(data["source"] == pins and data["intervals"] == intervals)
    require(gap * 1_000_000 <= data["gapUs"] < (gap + 1) * 1_000_000)
    require(
        data["idleReads"] == 0 and data["totalReads"] == 2 * (8 + len(intervals) - 1)
    )
    arms = {}
    for seconds, initial, final in zip(
        intervals, data["initial"], data["final"], strict=True
    ):
        validate(initial, 8, 0, stream=bool(seconds), first=True)
        validate(final, 8, 1, stream=bool(seconds))
        heartbeat = final["received_bytes"] - 8 * (127 if seconds else 119)
        require(heartbeat == (8 * 13 * (gap // seconds) if seconds else 0))
        arms[str(seconds) if seconds else "direct"] = {
            "openResponse": initial["received_bytes"] + initial["received_headers"],
            "changeResponse": final["received_bytes"] + final["received_headers"],
            "heartbeatBytes": heartbeat,
            **timing(final["us"]),
        }
    return {"gapUs": data["gapUs"], "idleReads": data["idleReads"], "arms": arms}


def pinned(path, pin):
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == pin)
    return json.loads(raw, object_pairs_hook=unique)


def reconstruct():
    return {
        **derive(pinned(RECORDED, PIN)),
        "idlePilot": idle(pinned(PILOT, PILOT_PIN), pilot=True),
        "idle": idle(pinned(IDLE, IDLE_PIN)),
    }


def check():
    report = reconstruct()
    require(
        json.dumps(report, sort_keys=True)
        == json.dumps(
            json.loads(REPORT.read_bytes(), object_pairs_hook=unique), sort_keys=True
        )
    )
    return report


if __name__ == "__main__":
    outcome = check()
    print("Synthetic HTTP clients, four runs, six updates per run")
    for method, runs in outcome["sizes"]["128"].items():
        s = runs["change"]
        print(
            method,
            s["reads"],
            "store reads,",
            s["clientResponse"],
            "bytes to clients,",
            s["p95us"],
            "us p95",
        )

"""Offline sensitivity analysis of previously observed Dunst screen receipts.

No new display events or merchant calls. Every thinning phase is synthetic.
"""

import gzip
import json
import sys
from itertools import pairwise

from . import catch_renew_dispatch as trial
from . import catch_renew_dispatch_pace as pace
from .catch_renew_dispatch import ROOT, need, sha

OUT = ROOT / "results/measured/catch-renew-evidence-sampling.json"
PIN = "f798ab5dfd1033e85011fff3deb2d4a46f146ba6793f9d53c238d49fcc438980"
PLAN = ROOT / "research/catch-renew-evidence-sampling-plan.ko.md"
PLAN_SHA = "5efff910c1cd8eec6ebd3f868473b93d4beb812c639661376ba8682bd1969977"
BREAK_PLAN = ROOT / "research/catch-renew-evidence-sampling-break-plan.ko.md"
BREAK_SHA = "cd237e5672c0b6c1b01b6e59d5ba8e76a77f90f32d48f1119b8b9505074c25ce"
BOUNDS = (0, 25, 50, 100, 150, 200, 300, 400, 500, 1000)
STRIDES = (1, 2, 3, 4, 5, 6, 8, 10, 15, 25)
GAP = 100
MIN_SPAN = 1000


def runs(frames):
    """Online summary of ordered samples. Never bridge a gap or unknown label."""
    current = None
    for ts, label in frames:
        if current:
            delta = ts - current[1]
            need(delta > 0)
            if label == current[3] and delta <= GAP:
                current[1] = ts
                current[2] = max(current[2], delta)
                continue
            yield current
        current = [ts, ts, 0, label]
    if current:
        yield current


def allowance(segments, sku, due):
    """Largest constant clock error certified, plus a per-stamp sufficient bound.

    The second bound checks whole runs. A sub-run might tolerate larger jitter.
    Both assume an ordered trace. -1 means insufficient evidence, even at zero.
    """
    jitter = last = clear = None
    for first, end, gap, label in segments:
        if label == sku:
            last, clear = end, None
            duration = end - first
            if duration >= MIN_SPAN:
                limit = min((duration - MIN_SPAN) // 2, (GAP - gap) // 2)
                jitter = max(jitter or 0, limit)
        elif label != "unknown" and last is not None and clear is None:
            clear = first
    if jitter is None or clear is None or clear - last > GAP or clear >= due:
        return -1, -1
    fixed = due - 1 - clear
    return fixed, min(fixed, jitter, (GAP - (clear - last)) // 2)


def raw_allowance(frames, sku, due):
    """Independent check via the original scorer and final observed clearance."""
    proof = trial.pixels(frames, sku, due)
    if proof["match"]:
        last = proof["last"]
        for ts, label in frames:
            if ts > last and label != "unknown":
                if ts - last <= GAP and ts < due:
                    return due - ts - 1
                break
    return -1


def checked(frames, segments, sku, due):
    offset, bound = allowance(segments, sku, due)
    need(offset == raw_allowance(frames, sku, due))
    return offset, bound


def traces():
    for doc in [*trial.verified(), pace.verified()]:
        for event in doc["data"]["events"]:
            slate = event["slate"]
            main = doc["mode"] == "measure" and event["case"].isdigit()
            for lane, frames in enumerate(event["frames"]):
                due = {}
                for slot in event["slots"]:
                    host = slot["results"][lane]["host"]
                    if host["status"] == "sent":
                        sku = host["ticket"]["sku"]
                        need(sku not in due)
                        due[sku] = slate["catalog"][sku]["until"] - slate["base"] * 1000
                yield frames, due, lane if main else None


def evaluate(screens, stride, phase, loss=0, start=0):
    """Return bounds in stable event, lane, slot order for one common phase."""
    fixed = []
    jitter = []
    kept = 0
    worst_gap = 0
    for frames, due, _ in screens:
        kept_frames = frames[phase::stride]
        if loss:
            kept_frames = [
                f for i, f in enumerate(kept_frames) if (i - start) % 50 >= loss
            ]
        kept += len(kept_frames)
        worst_gap = max(
            worst_gap,
            max(b[0] - a[0] for a, b in pairwise(kept_frames)),
        )
        segments = list(runs(kept_frames))
        for sku, deadline in due.items():
            offset, bound = checked(kept_frames, segments, sku, deadline)
            fixed.append(offset)
            jitter.append(bound)
    return fixed, min(jitter), kept, worst_gap


def summarize(screens, stride, loss=0):
    samples = [
        evaluate(screens, stride, phase, loss, start)
        for phase in range(stride)
        for start in range(50 if loss else 1)
    ]
    worst = [min(values) for values in zip(*(s[0] for s in samples), strict=True)]
    shared = [sum(x >= 0 for x in s[0]) for s in samples]
    main = [lane for _, due, lane in screens for _ in due]
    return {
        "nominal_ms": stride * 20,
        "drop_per_50": loss,
        "phases": len(samples),
        "kept_range": [min(s[2] for s in samples), max(s[2] for s in samples)],
        "max_gap_ms": max(s[3] for s in samples),
        "shared_phase_range": [min(shared), max(shared)],
        "all_phases_by_fixed_offset_ms": {
            str(b): sum(x >= b for x in worst) for b in BOUNDS
        },
        "all_phases_main_by_lane": [
            sum(x >= 0 and lane == i for x, lane in zip(worst, main, strict=True))
            for i in range(4)
        ],
        "fixed_ms_all": min(worst),
        "whole_run_jitter_ms_all": min(s[1] for s in samples),
    }


def main_clock_sensitivity(screens):
    """Post-hoc example on the original cadence, before thinning or masking."""
    main = [screen for screen in screens if screen[2] is not None]
    lanes = [lane for _, due, lane in main for _ in due]
    fixed = evaluate(main, 1, 0)[0]
    return {
        str(b): [
            sum(x >= b and lane == i for x, lane in zip(fixed, lanes, strict=True))
            for i in range(4)
        ]
        for b in BOUNDS
    }


def interruption(screens, length):
    """Counterexample: mask the center of each positive separately with blank."""
    incorrect = [0] * 5
    trials = 0
    for frames, due, _ in screens:
        for sku, deadline in due.items():
            indices = [i for i, (_, label) in enumerate(frames) if label == sku]
            start = len(indices) // 2 - length // 2
            changed = frames.copy()
            for i in indices[start : start + length]:
                changed[i] = [frames[i][0], "blank"]
            trials += 1
            for stride in range(1, 6):
                for phase in range(stride):
                    thin = changed[phase::stride]
                    fixed, _ = checked(thin, runs(thin), sku, deadline)
                    incorrect[stride - 1] += int(fixed >= 0)
    need(incorrect[0] == 0)
    return {
        "synthetic_blank_samples": length,
        "false_confirmations_by_nominal_ms": {
            str(stride * 20): {"false": n, "total": trials * stride}
            for stride, n in enumerate(incorrect, 1)
        },
    }


def sizes(traces):
    data = json.dumps(traces, separators=(",", ":")).encode()
    return {
        "entries": sum(map(len, traces)),
        "json_bytes": len(data),
        "gzip9_bytes": len(gzip.compress(data, compresslevel=9, mtime=0)),
    }


def report():
    need(sha(PLAN.read_bytes()) == PLAN_SHA)
    need(sha(BREAK_PLAN.read_bytes()) == BREAK_SHA)
    screens = list(traces())
    raw = [frames for frames, _, _ in screens]
    return {
        "scope": "Synthetic thinning and clock bounds on archived virtual displays",
        "sources": {
            p.relative_to(ROOT).as_posix(): digest
            for p, digest in (
                (trial.OUT, trial.PIN),
                (pace.OUT, pace.PIN),
                (PLAN, PLAN_SHA),
                (BREAK_PLAN, BREAK_SHA),
            )
        },
        "screens": len(screens),
        "submitted": sum(len(due) for _, due, _ in screens),
        "observed_raw": sizes(raw),
        "observed_runs": sizes([list(runs(frames)) for frames in raw]),
        "main_by_lane_by_fixed_offset_ms": main_clock_sensitivity(screens),
        "cadence": [summarize(screens, stride) for stride in STRIDES],
        "burst": [
            summarize(screens, stride, loss)
            for stride in (1, 2)
            for loss in range(1, 7)
        ],
        "interruption": [interruption(screens, k) for k in (1, 2, 3)],
    }


def main():
    result = report()
    if sys.argv[1:] == ["--json"]:
        print(json.dumps(result, indent=2))
    elif not sys.argv[1:]:
        raw = OUT.read_bytes()
        need(sha(raw) == PIN)
        expected = json.loads(raw)
        # Different zlib builds can emit different valid streams.
        for key in ("observed_raw", "observed_runs"):
            expected[key].pop("gzip9_bytes")
            result[key].pop("gzip9_bytes")
        need(result == expected)
        print("Verified", result["submitted"], "archived display receipts.")
    else:
        raise SystemExit("Use --json to print the analysis.")


if __name__ == "__main__":
    main()

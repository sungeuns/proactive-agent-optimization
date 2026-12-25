"""Follow-up on fresh merchant streams. The primary policy and fixtures stay frozen."""

import argparse
import gzip
import hashlib
import json

if __package__:
    from . import field
else:
    import field

SEEDS = (13411, 21803, 30509)
REPORT = field.REPORT.with_name("field-followup.json")
DATA = field.DATA.with_name("field-followup.jsonl.gz")
GAP = 3
ARMS = {
    "guarded_push": ("guarded_push", {}),
    "adaptive": ("adaptive", {}),
    "reserved": ("adaptive", {"reserve": True}),
    "cached": ("adaptive", {"reserve": True, "final": "cached", "gap": GAP}),
    "checkout": ("adaptive", {"reserve": True, "final": "checkout", "gap": GAP}),
    "checkout_0s": ("adaptive", {"reserve": True, "final": "checkout", "gap": 0}),
    "checkout_15s": ("adaptive", {"reserve": True, "final": "checkout", "gap": 15}),
}
PAIRS = (
    ("reserved", "adaptive"),
    ("cached", "reserved"),
    ("checkout", "cached"),
    ("checkout", "adaptive"),
    ("checkout", "guarded_push"),
)


def generate(output=None, count=field.CASES, merchants=None):
    digest = hashlib.sha256()
    totals = {b: {arm: field.Totals() for arm in ARMS} for b in (2, 4)}
    finals = {b: dict.fromkeys(ARMS, 0) for b in totals}
    pairs = {
        b: {f"{a}_vs_{p}": {"gained": 0, "lost": 0} for a, p in PAIRS} for b in totals
    }
    n = 0
    for seed in SEEDS:
        for case in field.histories("holdout", seed, count, merchants):
            n += 1
            truth = field.oracle(case)
            received = sum(at >= 0 for _, _, at in case.packets)
            entry = {"case": case._asdict(), "oracle": truth, "caps": {}}
            for budget in totals:
                outcomes = {}
                for arm, (policy, options) in ARMS.items():
                    reads = []
                    trace = field.play(
                        case, policy, budget, final_reads=reads, **options
                    )
                    score = field.grade(case, truth, trace)
                    totals[budget][arm].add(
                        bool(truth), len(case.packets), received, trace, score
                    )
                    finals[budget][arm] += len(reads)
                    outcomes[arm] = {
                        "trace": trace,
                        "score": score,
                        "final_reads": reads,
                    }
                for a, p in PAIRS:
                    first = outcomes[a]["score"].delay is not None
                    second = outcomes[p]["score"].delay is not None
                    if first != second:
                        pairs[budget][f"{a}_vs_{p}"]["gained" if first else "lost"] += 1
                entry["caps"][budget] = outcomes
            data = field.canonical(entry)
            digest.update(data)
            if output is not None:
                output.write(data)
    panels = {}
    for cap, rows in totals.items():
        results = {
            k: t.result() | {"final_reads": finals[cap][k]} for k, t in rows.items()
        }
        panels[str(cap)] = {"policies": results, "pairs": pairs[cap]}
    return {
        "synthetic": True,
        "seeds": SEEDS,
        "n": n,
        "gap_s": GAP,
        "caps": panels,
        "jsonl_sha256": digest.hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        result = generate()
    else:
        DATA.parent.mkdir(parents=True, exist_ok=True)
        part = DATA.with_suffix(".gz.part")
        with (
            part.open("wb") as f,
            gzip.GzipFile(
                filename="", fileobj=f, mode="wb", compresslevel=1, mtime=0
            ) as output,
        ):
            result = generate(output)
        part.replace(DATA)
        DATA.with_suffix(".gz.sha256").write_text(
            f"{field.packed_digest(DATA)}  {DATA.name}\n"
        )
    if DATA.exists():
        field.check_artifact(DATA, result["jsonl_sha256"])
    text = json.dumps(result, indent=2, allow_nan=False) + "\n"
    if args.check:
        if REPORT.read_text() != text:
            raise SystemExit("Follow-up run differs")
    else:
        REPORT.write_text(text)
    print(result["n"], "synthetic follow-up histories", result["jsonl_sha256"])


if __name__ == "__main__":
    main()

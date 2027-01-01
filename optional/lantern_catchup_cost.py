"""Post hoc bandwidth and retained change-window comparisons on the recorded sequence."""

import gzip
import zlib

from . import lantern_catchup_trial as trial
from .lantern_catchup_run import FAULTS, GAPS, MODES, decide, issue, mirror, normalize
from .lantern_forecast_trial import exact


def small(body):
    return min(len(body), len(gzip.compress(body, compresslevel=6, mtime=0)))


def cost(messages):
    return {
        "calls": len(messages),
        "raw": sum(map(len, messages)),
        "compressed": sum(map(small, messages)),
        "plus256": sum(map(small, messages)) + 256 * len(messages),
    }


def reduce_api(body):
    return mirror.encode(normalize(mirror.decode(body)))


def totals(doc, *, publish=issue):
    c = doc["cases"][0]
    seed = c["initial"][1]
    history = [seed["editions"][0]["rows"]]
    previous = [0, history[0], []]
    older = {}
    grouped = {
        k: []
        for k in (
            *MODES,
            "compact",
            "compact_direct",
            "compact_resume",
            "bootstrap",
            "compact_bootstrap",
        )
    }
    for p in ("one", "two"):
        body = mirror.encode(seed[p]["rows"])
        grouped["bootstrap"].append(body)
        grouped["compact_bootstrap"].append(reduce_api(body))
    retained = {k: [] for k in [1, 2, 3, 4, 6, 8, 12, 16, 24, 32]}
    clean_totals = []
    for t, s in enumerate(c["stages"]):
        notices, seq = publish(history, s, older)
        if FAULTS[t] != "stale":
            older = notices
        source = s["catalog"][1]
        stamp = source["editions"][-1]["clock"]
        expected = history[-1]
        prior = previous
        for mode in MODES:

            def save(kind, body, path, mode=mode):
                grouped[mode].append(body)
                if mode in ("direct", "full", "resume"):
                    key = {
                        "full": "compact",
                        "direct": "compact_direct",
                        "resume": "compact_resume",
                    }[mode]
                    grouped[key].append(
                        reduce_api(body) if path.startswith("/wp-json/") else body
                    )
                return trial.observe(kind, body, path)

            a, records, reason, _ = s["receipts"][mode]
            _, proofs, why, restored = decide(source, mode, a, notices, prior, save)
            exact([proofs, why], [records, reason])
            if mode == "resume":
                previous = [seq, restored, []]
        # Synthetic alternatives receive healthy publications on the same sequence.
        current = [mirror.encode(normalize(source[p]["rows"])) for p in ("one", "two")]
        clean_totals.extend(current)
        for k, msgs in retained.items():
            packet = mirror.publish(
                "demo", seq, stamp, history[-k - 1 :], approved=True
            )
            msgs.append(packet)
            doc = mirror.parse(packet, shop="demo", now=stamp, age=0)
            route, restored = mirror.restore(history[seq - GAPS[t]], seq - GAPS[t], doc)
            exact(route, "gap" if k < GAPS[t] else "changes")
            if restored is None:
                msgs.extend(current)
            else:
                exact(restored, expected)
    return (
        {k: cost(m) for k, m in grouped.items()},
        {"full": cost(clean_totals), **{k: cost(m) for k, m in retained.items()}},
    )


if __name__ == "__main__":
    doc = trial.load()
    trial.verify(doc)
    print("zlib", zlib.ZLIB_RUNTIME_VERSION)
    for section in totals(doc):
        for mode, scores in section.items():
            print(mode, scores)

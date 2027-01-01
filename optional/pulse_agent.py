"""Change detection on a public board. Capture real tool and HTTP counts, replay offline."""

import argparse
import hashlib
import json
import tempfile
from itertools import chain, repeat
from pathlib import Path

from optional import board_replay, skill_openclaw
from optional.placement import private_copy
from optional.return_agent import check, compact
from tools import board

REPORT = board_replay.ROOT / "results/pulse-agent.json"
WORKER = Path(__file__).with_suffix(".cjs")
SCHEDULE = (
    ("broad", 2),
    ("base", 3),
    ("sparse", 1),
    ("broad", 6),
    ("shipping", 8),
    ("stock", 4),
    ("expired", 3),
    ("shipping", 2),
    ("base", 1),
    ("broad", 2),
)
TIMELINE = tuple(chain.from_iterable(repeat(k, n) for k, n in SCHEDULE))
SECONDS = 5
CAP = 100000
ARMS = {
    "fixed": {"body": "on"},
    "fixed_hidden": {"body": "on", "hidden": True},
    "fresh": {"body": "off"},
    "half": {"body": "off", "stride": 2},
    "fresh_hidden": {"body": "off", "hidden": True},
    "bust": {"body": "bust"},
    "cached_marker": {"tag": "on", "body": "version"},
    "cached_board": {"tag": "off", "body": "on"},
    "version": {"tag": "off", "body": "version"},
    "timestamp": {"tag": "off", "body": "version", "timestamp": True},
    "change": {"tag": "off", "body": "off"},
    "change_bust": {"tag": "bust", "body": "bust"},
    "refresh": {"tag": "off", "body": "off", "refresh": True},
    "lease": {"tag": "off", "body": "version", "lease": True},
    "omitted_fee": {"tag": "off", "body": "version", "lease": True, "partial": True},
    "late": {"tag": "off", "body": "version", "lease": True, "lag": True},
}


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


def tag(rows, partial=False):
    if partial:
        rows = [r[:3] + r[4:] for r in rows]
    return sha(compact(rows))[:32]


def inputs():
    archive = board_replay.prepare()
    begin = archive["expired"]["board"]["read"]
    frames = []
    identity = {r[0]: r[1] for r in archive["base"]["board"]["rows"]}
    for i, phase in enumerate(TIMELINE):
        now = begin + i * SECONDS
        value = {**archive[phase]["board"], "read": now}
        rows = value["rows"]
        check(
            all(
                r[-1] >= now + 62
                and identity.get(r[0]) == r[1]
                and r[2] + r[3] == archive[phase]["carts"][r[0]]
                for r in rows
            ),
            "Invalid truth",
        )
        page = board.visible(value, html=True).decode()
        hidden = page.replace(
            "</html>",
            '<script type="application/json">'
            + board.encode(value).decode()
            + "</script></html>",
        )
        frames.append(
            {
                "now": now,
                "html": page,
                "hidden": hidden,
                "signal": json.dumps(
                    {"tag": tag(rows), "at": now}, separators=(",", ":")
                ),
                "partial": json.dumps(
                    {"tag": tag(rows, True), "at": now}, separators=(",", ":")
                ),
            }
        )
    return {"steps": frames, "arms": ARMS}


def measure():
    lab = private_copy(skill_openclaw)
    with tempfile.TemporaryDirectory() as temp:
        lab.SKILL = Path(temp).resolve()
        lab.WORKER = WORKER
        lab.FILES = ("inputs.json",)
        (lab.SKILL / "inputs.json").write_text(compact(inputs()))
        return lab.measure()


def replay(log, arm, frames, archive):
    """Match actual extracted-text fingerprints back to issued public records."""
    partial = arm.get("partial", False)
    board_keys = {}
    tag_keys = {}
    for i, frame in enumerate(frames):
        value = {**archive[TIMELINE[i]]["board"], "read": frame["now"]}
        text = board.visible(value, html=False).decode().rstrip("\n")
        board_keys[sha(text)] = (i, len(text), tag(value["rows"], partial))
        note = frame["partial" if partial else "signal"]
        text = json.dumps(json.loads(note), indent=2)
        tag_keys[sha(text)] = (i, len(text), json.loads(note)["tag"])
    check(len(board_keys) == len(tag_keys) == len(frames), "Ambiguous frame")
    stored = {}
    kept = last = None
    result = []

    def read(kind, mode, key, actions, source):
        record = next(actions, None)
        check(isinstance(record, list) and len(record) == 7, "Missing call")
        role, hits, cached, size, length, wrapped, digest = record
        signals = kind == "tag"
        keys = tag_keys if signals else board_keys
        check(role == kind and digest in keys, "Unexpected extraction")
        received, n, token = keys[digest]
        cache_key = (kind, key)
        hit = mode != "off" and cache_key in stored
        origin = stored[cache_key] if hit else source
        body = (
            ("partial" if partial else "signal")
            if signals
            else ("hidden" if arm.get("hidden") else "html")
        )
        check(
            cached is hit
            and hits == int(not hit)
            and received == origin
            and size == hits * len(frames[source][body].encode())
            and length == n
            and wrapped == n + 313
            and wrapped <= 4096,
            "HTTP or tool evidence differs",
        )
        stored[cache_key] = received
        return received, token

    for i, (frame, calls) in enumerate(zip(frames, log, strict=True)):
        source = max(0, i - 1) if arm.get("lag") else i
        marker = name = None
        now = frame["now"]
        actions = iter(calls)

        if "tag" in arm:
            marker, name = read(
                "tag", arm["tag"], i if arm["tag"] == "bust" else None, actions, source
            )
        needs_page = i % arm.get("stride", 1) == 0 and (
            marker is None
            or name != last
            or (arm.get("refresh") and now - frames[kept]["now"] > 15)
            or (arm.get("timestamp") and marker != kept)
        )
        if needs_page:
            key = i if arm["body"] == "bust" else None
            if arm["body"] == "version":
                key = (name, marker if arm.get("timestamp") else None)
            kept, last = read("board", arm["body"], key, actions, source)
        check(
            next(actions, None) is None and kept is not None, "Unexpected tool action"
        )
        verified = marker if arm.get("lease") else kept
        mismatch = marker is not None and name != last
        stale = now - frames[verified]["now"] > 15
        result.append(
            {"source": kept, "verified": verified, "mismatch": mismatch, "stale": stale}
        )
    return result


def cost(log):
    flat = list(chain.from_iterable(log))
    return {
        "calls": len(flat),
        "gets": sum(r[1] for r in flat),
        "body_gets": sum(r[1] for r in flat if r[0] == "board"),
        "marker_gets": sum(r[1] for r in flat if r[0] == "tag"),
        "bytes": sum(r[3] for r in flat),
        "text_chars": sum(r[4] for r in flat),
        "wrapped_chars": sum(r[5] for r in flat),
    }


def delay(truth, correct):
    # A watch becomes eligible again after at least one ineligible observation.
    # Detection only counts while the same uninterrupted opportunity still exists.
    miss = 0
    seconds = []
    for i, items in enumerate(truth):
        for pid in items.keys() - (truth[i - 1].keys() if i else set()):
            j = i
            while j < len(truth) and pid in truth[j] and pid not in correct[j]:
                j += 1
            if j == len(truth) or pid not in truth[j]:
                miss += 1
            else:
                seconds.append((j - i) * SECONDS)
    return {
        "immediate": seconds.count(0),
        "delayed": len(seconds) - seconds.count(0),
        "lost": miss,
        "max_seconds": max(seconds, default=None),
        "delay_seconds": sum(seconds),
    }


def scores(sequence, frames, archive, unchecked=False):
    expected = []
    chosen = []
    details = []
    for i, seen in enumerate(sequence):
        now = frames[i]["now"]
        target = {
            pid: v
            for pid, v in archive[TIMELINE[i]]["carts"].items()
            if v is not None and v <= CAP
        }
        board_rows = archive[TIMELINE[seen["source"]]]["board"]["rows"]
        hold = not unchecked and (seen["mismatch"] or seen["stale"])
        candidates = (
            {}
            if hold
            else {
                pid: unit + fee
                for pid, sku, unit, fee, end in board_rows
                if unit + fee <= CAP and end >= now + 62
            }
        )
        common = target.keys() & candidates.keys()
        correct = {pid for pid in common if candidates[pid] == target[pid]}
        expected.append(target)
        chosen.append(correct)
        details.append(
            {
                "eligible": len(target),
                "correct": len(correct),
                "false": len(candidates.keys() - target.keys()),
                "missed": len(target.keys() - candidates.keys()),
                "wrong_amount": len(common - correct),
                "held": int(hold),
                "exact_board": int(
                    not hold and board_rows == archive[TIMELINE[i]]["board"]["rows"]
                ),
            }
        )
    totals = {k: sum(x[k] for x in details) for k in details[0]}
    check(
        totals["eligible"]
        == totals["correct"] + totals["wrong_amount"] + totals["missed"],
        "Denominators",
    )
    return {
        **totals,
        "episodes": delay(expected, chosen),
        "steps": [list(x.values()) for x in details],
    }


def report(capture):
    data = inputs()
    frames = data["steps"]
    archive = board_replay.prepare()
    check(
        capture["node"] == "24.19.0" and set(capture["trace"]) == set(ARMS),
        "Wrong worker",
    )
    phases = {}
    for name, arm in ARMS.items():
        log = capture["trace"][name]
        sequence = replay(log, arm, frames, archive)
        phases[name] = {
            **cost(log),
            **scores(sequence, frames, archive),
            "observed": [x["source"] for x in sequence],
            "mismatched": sum(x["mismatch"] for x in sequence),
        }
        if name == "fixed":
            phases[name]["ignore_freshness"] = scores(sequence, frames, archive, True)
    return {
        "openclaw": skill_openclaw.VERSION,
        "worker": sha(WORKER.read_text()),
        "input": sha(compact(data)),
        "trace_sha256": sha(compact(capture)),
        "source": hashlib.sha256(board_replay.OBS.read_bytes()).hexdigest(),
        "seconds": SECONDS,
        "timeline": TIMELINE,
        "call_columns": [
            "kind",
            "gets",
            "cached",
            "bytes",
            "text_chars",
            "wrapped_chars",
            "text_sha256",
        ],
        "step_columns": [
            "eligible",
            "correct",
            "false",
            "missed",
            "wrong_amount",
            "held",
            "exact_board",
        ],
        "totals": {
            k: sum(p[k] for p in phases.values()) for k in ("calls", "gets", "bytes")
        },
        "results": phases,
        "capture": capture,
    }


def verify(result):
    check(
        compact(result) == compact(report(result["capture"])), "Recorded scores differ"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        result = report(measure())
        REPORT.write_text(compact(result) + "\n")
    else:
        result = json.loads(REPORT.read_bytes())
        verify(result)
    print(result["totals"])
    print(
        "arm calls GET bytes chars eligible correct false missed wrong_amount held exact_board immediate delayed lost"
    )
    for name in ARMS:
        r = result["results"][name]
        print(
            name,
            *(
                r[k]
                for k in (
                    "calls",
                    "gets",
                    "bytes",
                    "text_chars",
                    *result["step_columns"],
                )
            ),
            *(r["episodes"][k] for k in ("immediate", "delayed", "lost")),
        )


if __name__ == "__main__":
    main()

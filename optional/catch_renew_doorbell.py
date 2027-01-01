"""Independent audit of the 42 closed-tab notice sessions and X pixel templates.

Only the calibration frames are archived as pixels. The time series contains
template labels from the external sampler, not a replayable recording.
"""

import base64
import hashlib
import json
import zlib
from itertools import pairwise
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "results/measured/catch-renew-doorbell.json"
PIN = "2aaa123dabbe61f8ab01c6ed6c130fc71d51a55b2ff4d307ed54dc641bb0649b"
PLANS = {
    "plan": "6dcb3403b59116e5c616a86884e59ab0eeadc2668d1d5d7897e6812ceb062715",
    "matrix-plan": "f04687ea0c1c15c107f118646c89434668bc4476385bcea89e6dea8725c10194",
}
SOURCE = (
    "optional/catch_renew_doorbell_live.cjs",
    "tools/offerwatch_renew_encore.js",
    "tools/offerwatch_renew_doorbell.js",
)
SCENES = ("clear", "gap", "late", "steady", "off", "stock")
FOLLOW = ("repeat", "blocked", "crash")
KINDS = ("now", "last", "both")
DUE = 1800
DISPLAY = 1000
MAX_GAP = 100


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def need(ok):
    if not ok:
        raise ValueError("invalid closed-tab evidence")


def number(x):
    return type(x) is int and x >= 0


def compact(x):
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def push(message, earliest, length, status, value=100000, prior="stopped"):
    need(isinstance(message, dict))
    need(all(number(message[k]) for k in ("sent", "woke", "windows", "at", "bytes")))
    need(
        message["before"] == prior
        and message["windows"] == 0
        and message["bytes"] == length
    )
    need(
        message["status"] == status
        and earliest <= message["sent"] <= message["woke"] <= message["at"]
    )
    need(message["at"] - message["sent"] < 1000)
    if status == "requested":
        need(message["items"] == [[f"Mug · {value:,}원", "OfferWatch"]])
    else:
        need("items" not in message)


def templates(doc):
    need(set(doc["images"]) == {"blank", "exact", "wrong"})
    raw = {}
    for name, encoded in doc["images"].items():
        stream = zlib.decompressobj()
        image = stream.decompress(
            base64.b64decode(encoded, validate=True), 620 * 170 * 4 + 1
        )
        need(stream.eof and not stream.unused_data and len(image) == 620 * 170 * 4)
        raw[name] = image
    need(raw["blank"] == bytes(len(raw["blank"])))
    need(
        len(set(raw.values())) == 3
        and doc["keys"] == {sha(v): k for k, v in raw.items()}
    )
    need(len(doc["cal"]) == 3)
    last = 0
    for (label, fingerprint, message), expected in zip(
        doc["cal"], ("exact", "wrong", "exact"), strict=True
    ):
        need(label == expected and sha(raw[expected]) == fingerprint)
        price = 100001 if label == "wrong" else 100000
        push(
            message,
            last,
            len(compact({"op": "cal", "value": price})),
            "requested",
            price,
        )
        last = message["at"]

    # Both controls must show a panel. The 1 KRW change affects a small glyph area.
    def changed(name):
        a = raw["exact"]
        b = raw[name]
        return [i // 4 for i in range(0, len(a), 4) if a[i : i + 4] != b[i : i + 4]]

    glyph = changed("wrong")
    need(len(changed("blank")) == 64445 and len(glyph) == 176)
    need(all(171 <= p % 620 <= 182 and 51 <= p // 620 <= 66 for p in glyph))
    return last


def pixels(frames):
    """A run must start and end at observed exact samples strictly before expiry."""
    first = anchor = None
    previous = -1
    longest = over = bad = unknown = segments = 0
    last_over = None
    for at, label in frames:
        need(
            number(at)
            and at > previous
            and label in ("exact", "blank", "wrong", "unknown")
        )
        if label == "wrong":
            bad += 1
        if label == "unknown":
            unknown += 1
        if at >= DUE and label in ("exact", "wrong"):
            over += 1
            last_over = at - DUE
        if label == "exact" and at < DUE:
            if first is None:
                first = at
            if anchor is None or at - previous > MAX_GAP:
                anchor = at
                segments += 1
            longest = max(longest, at - anchor)
        else:
            anchor = None
        previous = at
    return {
        "first": first,
        "longest": longest,
        "timely": longest >= DISPLAY,
        "wrong": bad,
        "unknown": unknown,
        "segments": segments,
        "after": over,
        "last_after_ms": last_over,
    }


def payload(row, revision):
    """Reconstruct the small fixed fixture independently of the JS serializer."""
    start = row["start"]
    at = row["middle"] if revision == 3 else start + (240 if revision == 6 else 0)
    unit = 95000 if revision == 3 else 96000
    deadline = at + 30000 if revision == 3 else start + DUE
    rows = [
        ["Encore1", "CartLab", "63122", revision],
        ["P", "Mug", at, unit, 4000, 1, deadline, row["enrolled"] - 1000],
    ]
    if revision == 3:
        witnesses = [(1, 2, 100000), (1, 1, 102000), (2, 1, 100000)]
    else:
        witnesses = [(1, 1 if row["scene"] == "steady" else 4, 102000)]
    for width, idx, total in witnesses:
        if row["kind"] == "both" or (row["kind"] == "last" and idx == revision - 1):
            rows.append(["W", width, idx, total])
    raw = compact(rows)
    if row["html"]:
        raw = (
            "<table>"
            + "".join(
                "<tr>" + "".join(f"<td>{v}</td>" for v in line) + "</tr>"
                for line in rows
            )
            + "</table>"
        )
    return len(compact({"op": "check", "raw": raw}).encode("utf-8"))


def matrix():
    arms = [(k, h) for k in KINDS for h in (True, False)]
    for index, scene in enumerate(SCENES):
        for kind, html in arms[::-1] if index % 2 else arms:
            yield scene, kind, html
    for scene in FOLLOW:
        for html in (False, True):
            yield scene, "both", html


def audit_row(row):
    scene, kind = row["scene"], row["kind"]
    start = row["start"]
    first, result = row["first"], row["result"]
    need(all(number(row[k]) for k in ("enrolled", "middle", "start", "old")))
    need(row["enrolled"] < row["middle"] <= first["sent"])
    push(first, row["middle"], payload(row, 3), "off" if scene == "off" else "quiet")
    need(first["at"] + 180 <= start)
    later = scene in ("gap", "late")
    rev = 6 if later else 5
    evidence = scene != "steady" and (kind == "both" or (kind == "last" and not later))
    expected = "quiet"
    if scene == "off":
        expected = "off"
    elif evidence:
        expected = {"late": "late", "stock": "cart"}.get(scene, "requested")
    target = start + {"gap": 380, "late": 940}.get(scene, 0)
    push(result, target, payload(row, rev), expected)
    need(result["sent"] <= target + 100)
    requested = expected == "requested"
    need(len(row["calls"]) == int(requested or expected == "cart"))
    if row["calls"]:
        call = row["calls"][0]
        checked = call["reply"]["checked"]
        need(
            number(checked)
            and result["woke"] <= checked <= result["at"] < start + DUE - 1120
        )
        need(
            compact(call)
            == compact(
                {
                    "request": ["CartLab", "Mug", "63122", rev],
                    "reply": {
                        "shop": "CartLab",
                        "sku": "Mug",
                        "zone": "63122",
                        "rev": rev,
                        "total": 100000,
                        "end": start + DUE,
                        "currency": "KRW",
                        "quantity": 1,
                        "available": scene != "stock",
                        "checked": checked,
                    },
                }
            )
        )
    if scene == "repeat":
        push(
            row["repeated"],
            result["at"] + 159,
            payload(row, rev),
            "spent",
            prior="running",
        )
        need(number(row["closed"]) and row["repeated"]["at"] < row["closed"])
    else:
        need(row["repeated"] is None)
    if scene == "crash":
        need(
            row["state"] == "stopped"
            and number(row["stopped"])
            and result["at"] + 259 <= row["stopped"] < start + DUE
        )
    else:
        need(row["state"] == "running" and row["stopped"] is None)
    if requested and scene != "crash":
        need(number(row["closed"]) and start + DUE - 121 <= row["closed"] < start + DUE)
    else:
        need(row["closed"] is None)
    frames = row["frames"]
    need(
        len(frames) == 108
        and all(abs(frame[0] - i * 20) <= MAX_GAP for i, frame in enumerate(frames))
    )
    p = pixels(frames)
    need(all(b[0] - a[0] <= MAX_GAP for a, b in pairwise(frames)))
    need(not p["unknown"] and not p["wrong"] and p["segments"] == int(requested))
    if requested:
        need(p["first"] + start >= checked)
    if scene == "blocked":
        need(p["first"] >= 800)
    need(p["timely"] == (requested and scene != "blocked"))
    need(bool(p["after"]) == (scene == "crash"))
    if scene == "crash":
        need(all(label == "exact" for at, label in frames if at >= p["first"]))
    return start + frames[-1][0]


def audit(doc):
    need(doc["engine"] == "153.0.8010.12")
    need(doc["hash"] == {Path(p).name: sha((ROOT / p).read_bytes()) for p in SOURCE})
    prior = templates(doc)
    samples = doc["samples"]
    need(len(samples) == 42)
    old = 0
    for i, (row, case) in enumerate(zip(samples, matrix(), strict=True)):
        need(
            type(row["html"]) is bool
            and (row["scene"], row["kind"], row["html"]) == case
        )
        need(row["i"] == i and row["old"] == old and row["enrolled"] > prior)
        prior = audit_row(row)
        old = int(row["closed"] is None and row["result"]["status"] == "requested")
    return doc


def verified():
    for name, pin in PLANS.items():
        need(
            sha((ROOT / f"research/catch-renew-doorbell-{name}.ko.md").read_bytes())
            == pin
        )
    raw = PATH.read_bytes()
    need(sha(raw) == PIN)
    return audit(json.loads(raw))


def summary(doc):
    out = {}
    for name, html in (("html", True), ("json", False)):
        rows = [r for r in doc["samples"] if r["html"] is html]
        records = [pixels(r["frames"]) for r in rows]
        out[name] = {
            "trials": len(rows),
            "samples": sum(len(r["frames"]) for r in rows),
            "calls": sum(len(r["calls"]) for r in rows),
            "bytes": sum(
                r[k]["bytes"]
                for r in rows
                for k in ("first", "result", "repeated")
                if r[k]
            ),
            "requested": sum(r["result"]["status"] == "requested" for r in rows),
            "timely": sum(p["timely"] for p in records),
            "after": sum(p["after"] for p in records),
            "wrong": sum(p["wrong"] for p in records),
            "main": {
                kind: {
                    r["scene"]: pixels(r["frames"])["longest"]
                    for r in rows
                    if r["kind"] == kind and r["scene"] in SCENES
                }
                for kind in KINDS
            },
            "follow": {
                r["scene"]: pixels(r["frames"]) for r in rows if r["scene"] in FOLLOW
            },
        }
    return out


if __name__ == "__main__":
    print(json.dumps(summary(verified()), sort_keys=True))

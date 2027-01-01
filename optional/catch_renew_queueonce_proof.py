"""Reconcile the surviving host's grant, child exit, live cart and calibrated pixels."""

import base64
import json
import zlib
from collections import Counter, defaultdict

from . import catch_renew_queueonce as base
from . import catch_renew_queueonce_proof_capture as capture
from .catch_renew_crossing_woo import check, digest, same
from .catch_renew_wave import MS

PIN = "38c7fde5e6011ec20c1a3904ef79a64b7672f49b3787061de635e08c8fd74468"
SCENES = ("intact", "lost", "host", "closed", "lower", "fee", "revoke", "during")
PAIRS = [(fmt, m) for fmt in base.FORMATS for m in ("ack", "mark", "mark", "ack")]


def inspect(j, method, scene, k, b, stats, counts):
    same(j["role"], "render", "host")
    same(j["later"], {"state": "ready", "items": []}, "no further candidate")
    same(
        j["pending"],
        {
            "state": "ready",
            "items": [] if scene == "revoke" else [{"sku": k, "event": "H7"}],
        },
        "queue",
    )
    check(
        b["start"] <= j["start"] <= j["first"] <= j["end"] <= j["closed"] <= b["last"],
        "lifetime",
    )
    same(j["code"], {"host": 76, "closed": 74}.get(scene, 0), "host exit")
    turns = scene != "revoke"
    record = turns and scene != "fee"
    display = scene in ("intact", "closed", "lower") or (
        scene == "lost" and method == "mark"
    )
    fields = {"role", "later", "pending", "start", "first", "end", "closed", "code"}
    if turns:
        fields.update(["cart", "grant", "decision", "recorded"])
        same(j["grant"], "owner", "take")
        base.bill(j["cart"], k, scene, stats, counts)
        check(
            j["first"]
            <= j["cart"]["start"]
            < j["cart"]["end"]
            <= j["recorded"]
            <= j["end"],
            "recheck",
        )
        held = (scene, method) in (("during", "mark"), ("lost", "ack"))
        same(
            j["decision"],
            "hold" if held else "rejected" if scene == "fee" else "won",
            "decision",
        )
    if record:
        fields.add("writer")
        a, z, code = j["writer"]
        check(j["cart"]["end"] <= a < z <= j["recorded"], "child")
        same(code, 77 if scene == "lost" else 0, "writer exit")
        if scene == "during":
            fields.add("revoked")
            check(z <= j["revoked"] <= j["recorded"], "final withdrawal")
    if display:
        fields.update(["issue", "amount"])
        check("issue" in j and "amount" in j, "missing display record")
        a, z, tag, length = j["issue"]
        check(
            j["recorded"] <= a < z <= j["end"] and tag > 0 and length == 755,
            "notification",
        )
        same(j["amount"], 99000 if scene == "lower" else 100000, "price")
    same(sorted(j), sorted(fields), "fields")


def audit(doc):
    same(doc["sources"], capture.sources(), "input files")
    same(doc["mode"], "first", "one installation")
    shop = doc["shop"]
    base.reference.inspect(shop)
    label, raw = shop["lower"]
    img = zlib.decompress(base64.b64decode(raw, validate=True))
    check(
        len(img) == 620 * 170 * 4
        and digest(img) == label
        and label not in shop["templates"],
        "calibration",
    )
    stats = iter(shop["metrics"])
    setup = shop["setup"]
    same(setup["counts"], [2, 2, 0], "setup")
    prev = setup["at"] * MS
    for k, q in zip(base.prices.SKUS, shop["baseline"], strict=True):
        check(prev <= q["start"], "initial order")
        base.bill(q, k, "baseline", stats, Counter())
        prev = q["end"]
    report = {}
    for scene, rec in zip(SCENES, shop["scenes"], strict=True):
        same(rec["arms"], PAIRS, "sequence")
        same(rec["scene"], scene, "case")
        entry = defaultdict(Counter)
        k = "OW-F" if scene == "fee" else "OW-A"
        a, b = rec["rounds"]
        sale = rec["sale"]
        end = 1000 * (sale["base"] + 30)
        now = rec["row"]["receivedAt"]
        same(
            rec["row"],
            {
                "sku": k,
                "state": "active",
                "receivedAt": now,
                "until": end,
                "cost": 125,
                "hint": {"reviewAt": now},
            },
            "consent",
        )
        check(
            prev
            <= sale["state"]["at"] * MS
            <= sale["ready"] * MS
            <= now * MS
            < a["start"]
            < a["last"]
            < b["start"]
            < b["last"]
            < end * MS,
            "trial order",
        )
        for fmt in base.FORMATS:
            raw = rec["raw"][fmt]
            same(
                raw,
                base.offer.encode(
                    base.prices.document(sale["catalog"][k], fmt, True), fmt, "H7"
                ),
                "material",
            )
            same(
                base.offer.read(raw, fmt),
                {"unit": 96000, "event": "H7", "until": end},
                "terms",
            )
        if scene == "revoke":
            same(rec["replacement"], {**rec["row"], "state": "revoked"}, "revocation")
        if scene in ("fee", "lower"):
            check(
                a["last"] <= rec["change"]["at"] * MS <= rec["reference"]["start"],
                "changed",
            )
        same([a["role"], b["role"]], ["stage", "retry"], "rounds")
        for batch in (a, b):
            same(list(batch["jobs"]), list("01234567"), "lanes")
        for i, (_, m) in enumerate(PAIRS):
            j = a["jobs"][str(i)]
            first = Counter()
            base.worker(
                j, "queue", "stage", scene, k, a["start"], a["last"], end, stats, first
            )
            same(base.visibility(a, i, j, k, end)[:2], (False, False), "no early issue")
        q = rec["reference"]
        check(a["frames"][-1][-1][0] <= q["start"] < q["end"] <= b["start"], "observer")
        base.bill(q, k, scene, stats, Counter())
        for i, (_, m) in enumerate(PAIRS):
            j = b["jobs"][str(i)]
            meter = Counter()
            inspect(j, m, scene, k, b, stats, meter)
            seen, valid, unknown = base.visibility(b, i, j, k, end)
            entry[m].update(
                visible=int(seen),
                timely=int(valid),
                unknown=unknown,
                requests=meter["requests"] + 1,
            )
        report[scene] = dict(entry)
        prev = b["frames"][-1][-1][0]
    same(list(stats), [], "complete log")
    return report


def compute():
    raw = capture.path("first").read_bytes()
    same(digest(raw), PIN, "measurement")
    return audit(json.loads(raw))


if __name__ == "__main__":
    print(json.dumps(compute()))

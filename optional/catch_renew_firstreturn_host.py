"""Verify the isolated OpenClaw session reads and the distinct local decisions."""

import json
from hashlib import sha256

from tools import offerwatch_renew_firstreturn as app

from . import catch_renew_firstreturn_host_live as lab

PIN = "ed55060e3d8c412540a6c9230e1226ba1aff03b48e5314da05ae14c75ff73d46"
SESSIONS = (
    ("same", 1, [105000, 104000, 105000], "same", 3),
    ("again", 2, [104000, 105000, 120000, 105000], "card", 5),
    ("repeat", 2, [104000, 105000, 120000, 105000], "seen", 5),
    ("broken", 0, [], "hold", 5),
    ("gap", 7, [105000], "gap", 5),
    ("high", 6, [120000], "above", 6),
    ("off", 6, [120000, 105000], "off", 6),
)


def verify(data):
    app.need(data["sources"] == lab.sources())
    doc = data["observed"]
    app.need(
        {k: v for k, v in doc.items() if k != "sessions"}
        == {
            "openclaw": "2026.12.12",
            "client": "2.4.0",
            "runtime": "0d2bff2ec0e414d52df18854afed746f90259bf6b53c48292b773d2711cba41a",
            "network": ["lo"],
            "profile": "temporary",
            "model_calls": 0,
        }
    )
    for row, (stage, first, prices, status, seq) in zip(
        doc["sessions"], SESSIONS, strict=True
    ):
        public = (
            app.publish("demo", "OW-D", first, prices) if prices else {"status": "hold"}
        )
        reply = {"status": status}
        if status == "card":
            reply.update(amount=110000, version=5)
        app.need(
            row
            == {
                "text": json.dumps(public, separators=(",", ":")),
                "resources": 1,
                "tools": 0,
                "stage": stage,
                "local": reply,
                "position": seq,
            }
        )
    return doc


def frozen():
    raw = lab.OUT.read_bytes()
    app.need(sha256(raw).hexdigest() == PIN)
    return verify(json.loads(raw))


if __name__ == "__main__":
    print(json.dumps(frozen(), indent=2))

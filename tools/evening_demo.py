"""Illustrate the same sale getting shorter and longer without using a network."""

import base64
import hmac
import secrets
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import evening as e
from tools.agenda_demo import BASE, Local


def demo():
    key = secrets.token_hex(32)
    now = BASE
    instance = "df07be39-1079-48d1-b21b-1c9eb56e8f54"
    p = {
        "origin": e.c.LAB,
        "item": [11, "LEAD-B", 100000],
        "shipping": 2500,
        "prefer": BASE + 14,
        "earliest": BASE + 7,
        "lead": 8,
        "until": BASE + 27,
    }

    def proof(fetch, p, active):
        active()
        return [97500, 2500, 0, 100000], {
            "instance": instance,
            "start": BASE + 2,
            "end": BASE + 24,
        }

    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(e.c, "millis", lambda: now * 1000),
        patch.object(e, "cart", proof),
    ):
        home = Path(tmp) / "device"
        path = Path(tmp) / "key"
        path.touch(mode=0o600)
        path.write_bytes(e.c.compact({"secret": key, "origin": e.c.LAB}))
        e.begin(home, p, path, early=True)
        plan = []
        for offset, old, new in ((2, 0, 24), (5, 24, 16), (6, 16, 24)):
            now = BASE + offset
            msg = {
                "product": 11,
                "sku": "LEAD-B",
                "instance": instance,
                "start": BASE + 2,
                "previous": BASE + old if old else 0,
                "end": BASE + new,
                "read": now,
            }
            body = e.c.compact({"action": e.ACTION, "arg": msg})
            sig = base64.b64encode(hmac.digest(key.encode(), body, "sha256")).decode()
            status = e.receive(home, path, body, sig)
            plan.append(status["next"] // 1000 - BASE)
        now = BASE + 8
        skipped = e.tick(home, lambda _: Local({}))
        now = BASE + 14
        answer = e.tick(home, lambda _: Local({}))
        e.stop(home)
    return {
        "simulation": True,
        "planned_seconds": plan,
        "at_8s": skipped["state"],
        "carts": answer["spent"],
        "total": answer["alerts"][0]["total"],
    }

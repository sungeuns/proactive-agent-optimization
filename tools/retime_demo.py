"""Offline, deterministic merchant reschedule and duplicate delivery."""

import base64
import hmac
import secrets
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import retime as r
from tools.agenda_demo import BASE, Local, offer, policy


def demo():
    now = BASE
    p = policy() | {"cadence": 8}
    msg = {
        "product": 11,
        "sku": "LEAD-B",
        "read": BASE + 2,
        "previous": BASE + 16,
        "check_at": BASE + 3,
    }
    raw = r.c.compact({"action": r.ACTION, "arg": msg})
    secret = secrets.token_hex(32)
    sig = base64.b64encode(hmac.digest(secret.encode(), raw, "sha256")).decode()

    def cart(fetch, p, active):
        active()
        return (
            [97500, 2500, 0, 100000],
            {
                "read": now,
                "start": BASE + 3,
                "end": BASE + 11,
                "product": 11,
                "sku": "LEAD-B",
                "unit": 97500,
            },
            now * 1000,
        )

    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(r.c, "millis", lambda: now * 1000),
        patch.object(r.a, "quote", cart),
    ):
        root = Path(tmp)
        key = root / "shop"
        with key.open("xb") as out:
            key.chmod(0o600)
            out.write(r.c.compact({"origin": p["origin"], "secret": secret}))
        home = root / "watch"
        r.begin(home, p, key, corrections=True)
        before = r.tick(home, lambda _: Local(offer(now, BASE + 16, BASE + 24)))
        now += 2
        move = r.receive(home, key, raw, sig)
        duplicate = r.receive(home, key, raw, sig)
        now = move["next"] // 1000
        event = r.tick(home, lambda _: Local(offer(now, BASE + 3, BASE + 11)))
        r.a.stop(home)
        return {
            "simulation": True,
            "due_before_seconds": before["next"] // 1000 - BASE,
            "due_after_seconds": now - BASE,
            "duplicate": duplicate["state"],
            "reads": event["reads"],
            "carts": event["spent"],
            "confirmed_total": event["alerts"][0]["total"],
        }

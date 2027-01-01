"""Validate a shared origin against all recipient-local work and the on-wire grammar."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstecho as study
from . import catch_renew_firstecho_share_live as live

need = study.need
OUT = study.OUT.with_name("catch-renew-firstecho-share.json")
RAW = OUT.parent / "measured" / OUT.name
PIN = "369a85ffe6f0f919fdfb27c59c61a3685ab46ec59612f03656ba1f6923adb1f3"


def audit(r, n, shared):
    need(r["n"] == n and r["sharing"] is shared)
    doc = live.data()
    counts = Counter()
    for i, p in enumerate(r["points"], 1):
        active = n - int(i == 1 and n > 1) if i < 12 else n // 2
        origin = int(active > 0) if shared else active
        cold = active if i == 1 else int(i == 2 and n > 1)
        local304 = 0 if i == 11 else active - cold
        talk = 0 if i in (1, 11) else origin if shared else local304
        carts = (n + 1) // 2 if i == 11 else 0
        curr = doc if i >= 11 else doc | {"rows": doc["rows"][:1]}
        hint = study.public.signal.publish(curr)
        msg = study.public.response(hint, "json")
        same = study.public.response(hint, "json", msg["etag"])
        fresh = study.sizes(msg, "json", None)
        valid = study.sizes(same, "json", msg["etag"])
        warm = 0 if i == 1 else origin if shared else active - cold
        body = (origin - talk) * fresh["body"]
        request = warm * valid["sent"] + (origin - warm) * fresh["sent"]
        response = talk * valid["received"] + (origin - talk) * fresh["received"]
        need(
            p["us"] >= 0
            and p
            == {
                "slot": i,
                "delivered": active,
                "local304": local304,
                "get": origin,
                "validations": talk,
                "body": body,
                "bytes": request + response,
                "cart": carts,
                "shown": carts,
                "us": p["us"],
            }
        )
        counts.update({k: v for k, v in p.items() if k not in ("slot", "us")})
    need(len(r["points"]) == 12)
    return counts, sum(p["us"] for p in r["points"])


def summarize(doc):
    need(doc["sources"] == live.sources())
    total = {}
    for r, (n, shared) in zip(doc["results"], live.order(), strict=True):
        counts, elapsed = audit(r, n, shared)
        tag = "shared" if shared else "separate"
        rec = total.setdefault(str(n), {}).setdefault(
            tag, {"counts": counts, "microseconds": []}
        )
        need(rec["counts"] == counts)
        rec["microseconds"].append(elapsed)
    return {"total": total, "pin": PIN}


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def check():
    val = summarize(frozen())
    need(val == json.loads(OUT.read_bytes()))
    return val


if __name__ == "__main__":
    print(json.dumps(check()["total"]["256"]))

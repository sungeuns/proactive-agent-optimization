"""One reader per policy and format. Only an actual quote can move the watch."""

import json
import re
import sys
from unittest.mock import patch

from . import catch_renew_firstwake_client as agent

pulse, need, now = agent.pulse, agent.need, agent.now
# Keep the same display lanes, handlers and processes as the shipping trial.
LANES = dict(
    zip(
        agent.MODES,
        [(p, f) for p in ("1s", "5s", "once", "twice") for f in ("html", "ld")],
        strict=True,
    )
)
MODES = agent.MODES
WIRES = agent.MODES[4:]
PERIOD = {
    m: (1000 if p == "1s" else 5000) for m, (p, k) in LANES.items() if m not in WIRES
}


def render(price, kind):
    need(type(price) is int and 0 < price < 10**9)
    if kind == "html":
        return f"<p>매장 trial · 상품 INBOX-0 · 가격 {price:,} KRW · 재고 있음</p>"
    need(kind == "ld")
    return json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "Product",
            "sku": "INBOX-0",
            "offers": {
                "@type": "Offer",
                "seller": {"@type": "Organization", "name": "trial"},
                "availability": "https://schema.org/InStock",
                "priceCurrency": "KRW",
                "price": price,
            },
        },
        separators=(",", ":"),
    )


def read(doc, kind):
    if kind == "html":
        m = re.fullmatch(
            r"<p>매장 trial · 상품 INBOX-0 · 가격 ([0-9,]+) KRW · 재고 있음</p>", doc
        )
        need(m)
        n = int(m[1].replace(",", ""))
    else:
        n = json.loads(doc, object_pairs_hook=pulse.plan.terms.unique)["offers"][
            "price"
        ]
    need(render(n, kind) == doc)
    return n


def run(port, mode, **kw):
    original, request = pulse.clock, agent.get
    lane, kind = LANES[mode]
    checks = []
    previous = 100000

    def fetch(port, path, body=None):
        nonlocal previous
        raw = request(port, path, body)
        if path.startswith("cart/"):
            previous = json.loads(raw)["price"]
        return raw

    def monitor(*args):
        for e in original(*args):
            page = request(port, "item/" + mode).decode()
            n = read(page, kind)
            checks.append(
                {"event": e.copy(), "page": page, "previous": previous, "end": now()}
            )
            if n != previous:
                yield e

    with (
        patch.object(agent, "PERIOD", PERIOD),
        patch.object(agent, "WIRES", WIRES),
        patch.object(agent, "PAGES", {}),
        patch.object(agent, "get", fetch),
        patch.object(pulse, "clock", monitor),
    ):
        result = agent.run(port=port, mode=mode, **kw)
    return result | {"reads": checks, "policy": lane, "format": kind}


if __name__ == "__main__":
    print(json.dumps(run(**json.loads(sys.stdin.readline())), ensure_ascii=False))

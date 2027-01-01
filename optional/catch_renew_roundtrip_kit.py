"""Derive an offline viewing copy and a matched pair of seller CSVs from measured evidence."""

import base64
import re
import sys

from . import catch_renew_roundtrip as lab
from . import catch_renew_roundtrip_pool as pool
from . import catch_renew_roundtrip_prices as prices
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-Roundtrip.zip"
PAGE = ROOT / "docs/renew-roundtrip.ko.html"
PREFIX = "examples/renew-roundtrip/"


def history():
    periods = prices.PERIODS[1:]
    basic = prices.summary(prices.verified(), periods)
    shared = pool.summary(pool.verified(), periods)
    lab.need(basic["episodes"] == shared["episodes"])
    options = {k: [v["hits"], v["requests"], None] for k, v in basic["arms"].items()}
    for k, v in shared["results"].items():
        if k != "first_today":
            options[k] = [v["used"], v["used"], v["over_days"]]
    return {"events": basic["episodes"], "options": options}


def payload():
    doc = lab.verified()["repeat"]
    events = []
    shop = ["event,previous_krw,offer_krw,cart_krw,allowed,until_ms"]
    observations = ["event,arm,state,amount,first_ms,last_ms"]
    for e in doc["events"]:
        rev = e["rev"]
        start = e["start"]
        current = e["now"]["listing"]
        offer = current["total"]
        previous = e["old"]["cart"]["total"]
        reports = []
        for i, r in enumerate(e["results"]):
            h = r["host"]
            m = lab.pixels(r["frames"], offer)
            reports.append(
                {
                    "status": h["status"],
                    "loaded": h["loaded"],
                    "received": h.get("received"),
                    "bill": r.get("quote", {}).get("bill"),
                    "bytes": h["bytes"],
                    **m,
                }
            )
            if rev <= 8 and i in (0, 4):
                arm = "A" if i == 0 else "B"
                shown = f"shown,{offer},{m['first']},{m['last']}"
                result = shown if m["first"] is not None else "blank,,,"
                observations.append(f"v{rev},{arm},{result}")
        if rev <= 8:
            shop.append(f"v{rev},{previous},{offer},{offer},1,{lab.DUE}")
        events.append(
            {
                "rev": rev,
                "kind": e["case"],
                "start": start,
                "sent": e["sent"],
                "previous": previous,
                "public": e["old"]["listing"]["total"],
                "offer": offer,
                "final": (e["change"] or e["now"])["cart"]["total"],
                "allowed": e["case"] != "off"
                and not (e["case"] == "withdraw" and not rev % 2),
                "revoked": e["revoked"],
                "reports": reports,
            }
        )
    native = {}
    for e in doc["events"][:2]:
        x = e["now"]["listing"]
        native[str(x["total"])] = {
            "html": x["html"],
            "json": lab.compact(x["offer"]),
            "shipping": x["shipping"],
        }
    return {
        "events": events,
        "shop": "\n".join(shop) + "\n",
        "observations": "\n".join(observations) + "\n",
        "native": native,
        "lanes": doc["lanes"],
        "due": lab.DUE,
        "history": history(),
        "images": {k: doc["images"][k] for k in native},
    }


def page(data, kit=None):
    text = source(PREFIX + "template.html").decode()
    if not kit:
        text = re.sub(r"<footer>.*?</footer>", "", text, flags=re.DOTALL)
        text = re.sub(r'<button id="kit".*?</button>', "", text)
        lab.need("href=" not in text)
    bundle = base64.b64encode(kit or b"").decode()
    raw = lab.compact(data).replace("<", r"\u003c")
    for name, val in {
        "DATA": f'const data = {raw};\nconst bundle = "{bundle}";',
        "AUDIT": source("tools/offerwatch_renew_roundtrip_audit.js").decode(),
        "UI": source(PREFIX + "ui.js").decode(),
    }.items():
        marker = "/* " + name + " */"
        lab.need(text.count(marker) == 1 and "</script" not in val.lower())
        text = text.replace(marker, val)
    return text.encode()


def bundle(data):
    return _zip(
        {
            "시작.ko.md": source("pilot/renew-roundtrip.ko.md"),
            "실습.html": page(data),
            "check.cjs": source("tests/renew-roundtrip-agent.cjs"),
            "data.json": lab.compact(data).encode(),
            "events.csv": data["shop"].encode(),
            "receipts.csv": data["observations"].encode(),
            **{
                f"offerwatch_renew_roundtrip{ext}": source(
                    f"tools/offerwatch_renew_roundtrip{ext}"
                )
                for ext in (".js", "_audit.js", "_audit.cjs")
            },
        }
    )


def main():
    data = payload()
    raw = bundle(data)
    html = page(data, raw)
    if sys.argv[1:] == ["--write"]:
        KIT.parent.mkdir(exist_ok=True)
        KIT.write_bytes(raw)
        PAGE.write_bytes(html)
    lab.need(PAGE.read_bytes() == html)
    for p in (KIT, ROOT / KIT.name):
        if p.exists():
            lab.need(p.read_bytes() == raw)
    print(KIT.name, len(raw), lab.digest(PAGE))


if __name__ == "__main__":
    main()

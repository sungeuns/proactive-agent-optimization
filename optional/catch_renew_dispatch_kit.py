"""Generate the offline queue player, merchant preflight and aggregate A/B check."""

import base64
import re
import sys

from . import catch_renew_dispatch as trial
from . import catch_renew_dispatch_pace as pace
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-DeadlineReplay.zip"
PAGE = ROOT / "docs/renew-dispatch.ko.html"
PREFIX = "examples/renew-dispatch/"
SCRIPTS = [
    "offerwatch_renew_dispatch" + k
    for k in (".js", "_feed.js", "_field.js", "_pace.js")
]


def payload():
    catalog = []
    files = trial.verified() + [pace.verified()]
    for doc in files:
        d = doc["data"]
        metrics = {(r["rev"], r["lane"]): r for r in trial.audit(doc)}
        for e in d["events"]:
            case = e["case"]
            slate = e["slate"]
            base = slate["base"] * 1000
            seq = []
            for s in e["slots"]:
                choices = []
                for i, a in enumerate(s["results"]):
                    r = metrics[s["rev"], i]
                    h = a["host"]
                    choices.append(
                        {
                            "status": r["status"],
                            "screen": r["screen"],
                            "loaded": h["loaded"],
                            "ticket": h.get("ticket"),
                            "guard": h.get("guard"),
                            "received": h.get("received"),
                            "bytes": h["bytes"],
                            "bill": a.get("quote", {}).get("bill"),
                        }
                    )
                seq.append(
                    {
                        "rev": s["rev"],
                        "keys": s["keys"],
                        "at": s["sent"],
                        "choices": choices,
                    }
                )
            group = (
                "plain"
                if doc["mode"] == "measure"
                else "slow"
                if case.startswith("slow")
                else "sorted"
            )
            catalog.append(
                {
                    "case": case,
                    "group": "pace" if doc["mode"] == "pace" else group,
                    "base": base,
                    "catalog": slate["catalog"],
                    "slots": seq,
                }
            )
    # Use identical calibrated samples for both desktop runs.
    trial.need(
        all(files[0]["data"]["templates"] == f["data"]["templates"] for f in files)
    )
    images = files[0]["data"]["images"]
    return {"episodes": catalog, "images": {k: images[k] for k in trial.SKUS}}


def page(data, kit=None):
    text = source(PREFIX + "template.html").decode()
    if not kit:
        text = re.sub(r"<footer>.*?</footer>", "", text, flags=re.DOTALL)
        text = re.sub(r'<button id="kit".*?</button>', "", text)
        trial.need("href=" not in text)
    bundle = base64.b64encode(kit or b"").decode()
    raw = trial.compact(data).replace("<", r"\u003c")
    for k, v in {
        "DATA": f'const data = {raw};\nconst bundle = "{bundle}";',
        "TOOLS": "\n".join(source("tools/" + name).decode() for name in SCRIPTS),
        "UI": source(PREFIX + "ui.js").decode(),
    }.items():
        marker = "/* " + k + " */"
        trial.need(text.count(marker) == 1 and "</script" not in v.lower())
        text = text.replace(marker, v)
    return text.encode()


def bundle(data):
    sample = next(
        x for x in data["episodes"] if x["case"] == "735" and x["group"] == "plain"
    )
    return _zip(
        {
            "시작.ko.md": source("pilot/renew-dispatch.ko.md"),
            "실습.html": page(data),
            "data.json": trial.compact(data).encode(),
            "products.json": trial.compact(
                [v["offer"] for v in sample["catalog"].values()]
            ).encode(),
            "check.cjs": source("tests/renew-dispatch-agent.cjs"),
            "field.cjs": source("tests/renew-dispatch-field.cjs"),
            **{
                name: source("tools/" + name)
                for name in SCRIPTS + ["offerwatch_renew_dispatch_feed.cjs"]
            },
        }
    )


def main():
    data = payload()
    z = bundle(data)
    html = page(data, z)
    if sys.argv[1:] == ["--write"]:
        KIT.parent.mkdir(exist_ok=True)
        KIT.write_bytes(z)
        PAGE.write_bytes(html)
    trial.need(PAGE.read_bytes() == html)
    for p in (KIT, ROOT / KIT.name):
        if p.exists():
            trial.need(p.read_bytes() == z)
    print(KIT.name, len(z), trial.sha(html))


if __name__ == "__main__":
    main()

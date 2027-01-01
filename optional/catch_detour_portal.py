"""Keep both offline walkthroughs and the browser results tied to the trials."""

import base64
import hashlib
import io
import json
import re
import sys
import zipfile

from . import catch_detour as trial
from . import catch_detour_steps as follow
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

PAGE = ROOT / "docs/catch-detour.ko.html"
KIT = ROOT / "artifacts/OfferWatch-Detour.zip"


def b64(data):
    return base64.b64encode(data).decode("ascii")


def kit(doc):
    w = doc["waves"][4]
    need((w["case"], w["kind"], w["offset"]) == ("sleep", "fee", 360))
    files = {"START.ko.md": (ROOT / "pilot/catch-detour.ko.md").read_bytes()}
    for name in ("offerwatch_catch_detour.py", "offerwatch_catch_detour_steps.py"):
        files[name] = (ROOT / "tools" / name).read_bytes()
    for mode, target in (("html", "price.html.json"), ("api", "product.api.json")):
        sample = w["watches"][mode + "-pair"]["log"]
        first = sample[0]["probes"][0]
        step = next(t for t in sample if t["watch"]["status"] == "fetch")
        p = step["probes"][-1]
        need(p["mode"] == mode)
        files[target] = canonical(
            {
                "sku": "SKU0000",
                "cap": 100000,
                "now": p["end"],
                "earlier": json.loads(first["body"])["rows"][0],
                "product": json.loads(p["body"]) if mode == "api" else p["body"],
            }
        )
    public = [
        "StoreBOOK",
        [[10, 120000], [11, 90000], [12, 100000], [13, 80000], [14, 80000]],
    ]
    files["merchant.json"] = canonical(public)
    files["device.json"] = canonical(
        ["StoreBOOK", 100000, 10, 14, follow.steps.run("publish", public)]
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in sorted(files.items()):
            z.writestr(zipfile.ZipInfo(name), data, zipfile.ZIP_DEFLATED)
    return out.getvalue()


def content():
    doc = trial.read()
    rows = trial.audit(doc)
    buf = kit(doc)
    results = []
    for wave, arms in zip(doc["waves"], rows, strict=True):
        readings = []
        for name in trial.ARMS:
            item = arms[name]
            score = item["score"]
            readings.append(
                [
                    int(score["timely"]),
                    item["tls"],
                    item.get("arrived"),
                    score["first_ms"],
                    score["ms"],
                    score["margin_ms"],
                    item.get("backup", 0),
                ]
            )
        results.append([wave["case"], wave["kind"], wave["offset"], readings])
    panels = follow.read()["outages"]
    return {
        "trials": results,
        "history": {k: v["levels"] for k, v in panels.items()},
        "kit": b64(buf),
        "sha": digest(buf),
        "bytes": len(buf),
    }


def render(source, obj):
    text, n = re.subn(
        r'data-kit="[A-Za-z0-9+/=]*"',
        lambda _: 'data-kit="' + b64(canonical(obj)) + '"',
        source,
    )
    need(n == 1)
    for tag in ("script", "style"):
        (part,) = re.findall("<" + tag + ">(.*?)</" + tag + ">", text, re.DOTALL)
        hashed = b64(hashlib.sha256(part.encode()).digest())
        text, n = re.subn(
            tag + r"-src 'sha256-[A-Za-z0-9+/=]*'",
            tag + "-src 'sha256-" + hashed + "'",
            text,
        )
        need(n == 1)
    need("connect-src 'none'" in text)
    return text


def check(refresh=False):
    obj = content()
    page = PAGE.read_text("utf8")
    replacement = render(page, obj)
    if refresh and replacement != page:
        need(PAGE.resolve() == PAGE)
        PAGE.write_text(replacement, encoding="utf8")
    need(PAGE.read_bytes() == replacement.encode())
    return obj


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--refresh"], ["--starter"]))
    obj = check(sys.argv[1:] == ["--refresh"])
    if sys.argv[1:] == ["--starter"]:
        need(KIT.resolve() == KIT)
        if not KIT.exists():
            with KIT.open("xb") as file:
                file.write(base64.b64decode(obj["kit"]))
        need(digest(KIT.read_bytes()) == obj["sha"])
    print(len(obj["trials"]), obj["bytes"], obj["sha"])

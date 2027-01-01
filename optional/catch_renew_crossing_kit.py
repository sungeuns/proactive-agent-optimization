"""Compile the self-contained Korean lab and its separate seller and device examples."""

import base64
import io
import json
import re
import sys
import zipfile

from . import catch_renew_crossing as core
from . import catch_renew_crossing_pair as pair
from . import catch_renew_roster_kit as roster
from .catch_renew_crossing_demand import demand
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

need = core.need
KIT = ROOT / "artifacts/OfferWatch-Crossing.zip"
WEB = ROOT / "docs/renew-crossing.ko.html"
EX = "examples/renew-crossing/"
JS = (
    "crossing",
    "crossing_check",
    "finishline",
    "crossing_publish",
    "crossing_overlap",
)
CHANGE = "results/measured/catch-renew-crossing-change.json"


def change():
    raw = source(CHANGE)
    need(
        core.sha(raw)
        == "bc7b0875904712970bbdee70652d2126affd16fd8be49a3c320862f289adbbd0"
    )
    need(
        core.sha(source("research/catch-renew-crossing-change-plan.ko.md"))
        == "9baba21996ab5cd3cdcff1f633fa8d36b43e7415c0009ee1274ab239c4796e17"
    )
    doc = json.loads(raw)
    names = ("finishline", "crossing", "crossing_check")
    need(
        doc["hashes"]
        == [core.sha(source("tools/offerwatch_renew_" + n + ".js")) for n in names]
    )
    out = {}
    for s in doc["cases"]:
        p = s["page"]
        cut = s["changed"] or p["revoked"]
        for v in p["views"]:
            r = out.setdefault(
                v["name"],
                {
                    "stable": 0,
                    "revoked": 0,
                    "wrong": 0,
                    "wrongFirst": 0,
                    "frames": 0,
                    "worst": 0,
                },
            )
            stamps = [t for t, _ in v["seen"]]
            bad = [t for t in stamps if cut and t >= cut]
            if not cut and stamps and core.app.longest([stamps], 1750) >= 1000:
                r["stable"] += 1
            if bad:
                r["revoked"] += int(s["test"] == "revoke")
                r["wrong"] += 1
                r["wrongFirst"] += int(bad[0] == stamps[0])
                r["frames"] += len(bad)
                r["worst"] = max(r["worst"], bad[-1] - bad[0])
    return out


def evidence():
    archive = core.verified()
    scores = [core.stats(archive)]
    for flag in (False, True):
        scores.append(
            core.stats(
                {
                    m: [r for r in rows if r["fail"] == flag]
                    for m, rows in archive.items()
                }
            )
        )
    repeat = pair.verified()
    return {
        "scores": scores,
        "pair": core.stats(repeat),
        "outcomes": pair.outcomes(repeat),
        "change": change(),
        "demand": demand(),
    }


def screen(data, kit=None):
    text = source(EX + "template.html").decode()
    if kit is None:
        text = re.sub(r"<footer>.*?</footer>", "", text, flags=re.DOTALL)
        text = text.replace('id="kit"', 'id="kit" hidden disabled')
        need("href=" not in text)
    raw = json.dumps(data, separators=(",", ":")).replace("<", r"\u003c")
    blob = base64.b64encode(kit or b"").decode()
    for k, s in {
        "DATA": f'const data = {raw};\nconst bundle = "{blob}";',
        "AUDIT": source("tools/offerwatch_renew_crossing_overlap.js").decode(),
        "CLIENT": source(EX + "ui.js").decode(),
    }.items():
        marker = "/* " + k + " */"
        need(text.count(marker) == 1 and "</script" not in s.lower())
        text = text.replace(marker, s)
    return text.encode()


def bundle(data):
    with zipfile.ZipFile(io.BytesIO(roster.bundle())) as base:
        files = {
            ("개인비서.ko.md" if n == "시작.ko.md" else n): base.read(n)
            for n in base.namelist()
        }
    for name in JS:
        filename = "offerwatch_renew_" + name + ".js"
        files[filename] = source("tools/" + filename)
    for name in ("seller.ko.md", "prices.csv", "receipts.csv", "try.cjs"):
        files[name] = source(EX + name)
    for name in (
        "renew-crossing-agent.cjs",
        "renew-crossing-publish.cjs",
        "renew-crossing-overlap.cjs",
    ):
        files[name] = source("tests/" + name)
    files["시작.ko.md"] = source("pilot/renew-crossing.ko.md")
    files["실습.html"] = screen(data)
    return _zip(files)


def main():
    data = evidence()
    kit = bundle(data)
    html = screen(data, kit)
    if sys.argv[1:] == ["--write"]:
        KIT.parent.mkdir(exist_ok=True)
        KIT.write_bytes(kit)
        WEB.write_bytes(html)
    need(WEB.read_bytes() == html)
    for path in (KIT, ROOT / KIT.name):
        if path.exists():
            need(path.read_bytes() == kit)
    print(KIT.name, len(kit), core.sha(kit))


if __name__ == "__main__":
    main()

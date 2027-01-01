"""Build a local device lab with playback derived from validated frame samples."""

import base64
import io
import json
import re
import sys
import zipfile

from . import catch_renew_finishline as f
from . import catch_renew_roster_kit as roster
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-FinishLine.zip"
WEB = ROOT / "docs/renew-finishline.ko.html"
EX = "examples/renew-finishline/"
JS = (
    "tools/offerwatch_renew_finishline.js",
    "tools/offerwatch_renew_finishline_pane.js",
)


def band(stamps):
    start = last = None
    for t in stamps:
        if start is None or t - last > 100:
            start = t
        if t - start >= 1000:
            return t
        last = t
    return None


def evidence():
    cases = []
    trials = []
    for i, path in enumerate((f.PATH, f.RACE)):
        validated = f.archived(i)
        arms = {m: [] for m in validated}
        for rep, run in enumerate(json.loads(path.read_bytes())["runs"]):
            for world, w in run["worlds"].items():
                label = {"plain": "일반", "reserved": "재고 보류", "fee": "1원 수수료"}[
                    world
                ]
                for z, records in w["groups"].items():
                    title = f"{rep + 1}차 · {z} · {label}"
                    if not i:
                        cases.append(title)
                    else:
                        f.need(cases[len(arms["fresh"])] == title)
                    for r in records:
                        m = r["method"]
                        a = validated[m][len(arms[m])]
                        f.need(
                            a["zone"] == z
                            and a["world"] == world
                            and a["rep"] == rep
                            and not a["wrong"]
                        )
                        items = [
                            [k.split(" ")[0], v[0][0], band(v[0])]
                            for k, v in r["page"]["visible"].items()
                        ]
                        f.need(sum(x[2] is not None for x in items) == a["correct"])
                        arms[m].append(
                            {"n": a["eligible"], "items": a["items"], "rows": items}
                        )
        trials.append(arms)
    return {"cases": cases, "trials": trials}


def screen(data, kit=None):
    text = source(EX + "template.html").decode()
    if kit is None:
        text = re.sub(r'<a href="index.html">[^<]+</a>', "", text)
        text = re.sub(r"<footer>.*?</footer>", "", text, flags=re.DOTALL)
        text = text.replace('id="kit"', 'id="kit" hidden disabled')
        f.need("href=" not in text)
    raw = json.dumps(data, separators=(",", ":")).replace("<", r"\u003c")
    b64 = base64.b64encode(kit or b"").decode()
    for k, script in {
        "LIBRARY": "\n".join(source(name).decode() for name in JS),
        "DATA": f'const data = {raw};\nconst bundle = "{b64}";',
        "CLIENT": source(EX + "ui.js").decode(),
    }.items():
        marker = "/* " + k + " */"
        f.need(text.count(marker) == 1 and "</script" not in script.lower())
        text = text.replace(marker, script)
    return text.encode()


def bundle(data):
    with zipfile.ZipFile(io.BytesIO(roster.bundle())) as base:
        files = {
            ("개인비서.ko.md" if n == "시작.ko.md" else n): base.read(n)
            for n in base.namelist()
        }
    files.update({name.split("/")[1]: source(name) for name in JS})
    files["시작.ko.md"] = source("pilot/renew-finishline.ko.md")
    files["check.cjs"] = source("tests/renew-finishline-agent.cjs").replace(
        b"../tools/offerwatch_", b"./offerwatch_"
    )
    files["try.cjs"] = source(EX + "try.cjs")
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
    f.need(WEB.read_bytes() == html)
    for path in (KIT, ROOT / KIT.name):
        if path.exists():
            f.need(path.read_bytes() == kit)
    print(KIT.name, len(kit), f.sha(kit))


if __name__ == "__main__":
    main()

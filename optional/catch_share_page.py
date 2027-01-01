"""Portable example and a local visual readout of the measured TLS runs."""

import base64
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "docs/catch-share.ko.html"
KIT = "OfferWatch-Share.zip"
OUT = ROOT / "artifacts" / KIT
FILES = (
    "pilot/catch-share.ko.md",
    "tools/catch-share.js",
    "tools/catch-share-index.js",
    "tools/catch-share-repeat.js",
    "tools/offerwatch_catch_share.cjs",
)
WIRE = "d85bd1f03772e3bbc45f33a439ba49597a4612a70d503e0b9b694969a150d5e9"
REPEAT = "bb2c857a8f0150dbf5f2d77509132d9ee2a62a9905fc240845c8e09b590aa01f"


def need(ok):
    if not ok:
        raise ValueError("Share preview mismatch")


def encoded(data):
    return base64.b64encode(data).decode("ascii")


def kit():
    body = io.BytesIO()
    with zipfile.ZipFile(body, "w") as dest:
        for name in FILES:
            member = zipfile.ZipInfo(
                name if name.startswith("tools/") else "START.ko.md"
            )
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            dest.writestr(member, (ROOT / name).read_bytes())
    return body.getvalue()


def data():
    def read(name, pin):
        raw = (ROOT / f"results/measured/catch-share-{name}.json").read_bytes()
        need(hashlib.sha256(raw).hexdigest() == pin)
        return json.loads(raw)

    rows = read("wire", WIRE)["runs"]
    repeat = read("repeat", REPEAT)
    need(len(rows) == 240)
    stats = {}
    for r in rows:
        target = stats.setdefault(r["group"], {}).setdefault(r["method"], [0] * 7)
        target[0] += r["requests"]
        target[1] += r["connections"]
        target[2] += r["tx"] + r["rx"]
        target[3] += r["agent"] + r["server"] + r["prep"]
        for yes, ok, extra in r["outcome"]:
            target[4] += yes
            target[5] += ok
            target[6] += extra
    return {"stats": stats, "decision": repeat["outcomes"], "kit": encoded(kit())}


def render():
    html = (ROOT / "tools/catch-share.html").read_text(encoding="utf8")
    js = (ROOT / "tools/catch-share-page.js").read_text(encoding="utf8")
    code = "const experiment=" + json.dumps(data(), separators=(",", ":")) + ";\n" + js
    need(
        html.count("@SCRIPT@") == 1
        and html.count("@HASH@") == 1
        and "</script" not in code.lower()
    )
    content = html.replace("@SCRIPT@", code)
    source = content.split("<script>")[1].split("</script>")[0].encode()
    return content.replace("@HASH@", encoded(hashlib.sha256(source).digest())).encode()


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--write"]))
    out = render()
    if sys.argv[1:]:
        OUT.parent.mkdir(exist_ok=True)
        FILE.write_bytes(out)
        OUT.write_bytes(kit())
    need(FILE.read_bytes() == out)
    for candidate in (ROOT / KIT, OUT):
        if candidate.is_file():
            need(candidate.read_bytes() == kit())
    print("Verified offline price events, transfer figures and embedded ZIP")

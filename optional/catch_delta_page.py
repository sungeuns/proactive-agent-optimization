"""Keep the offline replay, the executable and its instructions in sync."""

import base64
import io
import json
import sys
import zipfile

from . import catch_delta as lab
from . import catch_delta_screen as screen

ROOT = lab.ROOT
GUIDE = ROOT / "pilot/catch-delta.ko.md"
ARCHIVE = "OfferWatch-Delta.zip"
OUT = ROOT / "artifacts" / ARCHIVE
PAGE = ROOT / "docs/catch-delta.ko.html"


def package():
    files = {
        "__main__.py": b"from tools.offerwatch_catch_delta_cli import main\nmain()\n",
        "tools/__init__.py": b"",
        "START.ko.md": GUIDE.read_bytes(),
    }
    for suffix in ("bridge", "origin_mcp", "delta", "delta_cli", "delta_mcp"):
        f = f"tools/offerwatch_catch_{suffix}.py"
        files[f] = (ROOT / f).read_bytes()
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        for name, raw in files.items():
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, raw)
    return stream.getvalue()


def payload():
    data = json.loads(lab.FILE.read_bytes())
    lab.verify(data)
    original = screen.verify(json.loads(screen.FILE.read_bytes()))
    screens = {
        k: {
            lane: {tag: v[tag] for tag in ("hit", "shown", "ms", "incorrect", "result")}
            for lane, v in row.items()
        }
        for k, row in original.items()
    }
    return {
        "scale": data["scale"],
        "screens": screens,
        "targets": screen.TARGET,
        "unchanged": data["unchanged"],
    }


def render(kit):
    html = (ROOT / "tools/catch-delta.html").read_text()
    code = (ROOT / "tools/catch-delta-page.js").read_text()
    data = lab.agent.encode(payload()).decode()
    lab.need("<" not in data and "</script" not in code)
    for mark, raw in (
        ("__KIT__", base64.b64encode(kit).decode()),
        ("__GUIDE__", base64.b64encode(GUIDE.read_bytes()).decode()),
        ("__LAB__", data),
        ("__CLIENT__", code),
    ):
        lab.need(html.count(mark) == 1)
        html = html.replace(mark, raw)
    return html.encode()


def main():
    lab.need(sys.argv[1:] in ([], ["--write"]))
    kit = package()
    html = render(kit)
    if sys.argv[1:]:
        OUT.parent.mkdir(exist_ok=True)
        OUT.write_bytes(kit)
        PAGE.write_bytes(html)
    lab.need(PAGE.read_bytes() == html)
    for path in (OUT, ROOT / ARCHIVE):
        if path.is_file():
            lab.need(path.read_bytes() == kit)
    print("Verified single-file recovery exercise and offline kit", len(kit))


if __name__ == "__main__":
    main()

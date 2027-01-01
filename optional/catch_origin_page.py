"""Build a self-contained practice page and the standard library zipapp."""

import base64
import io
import json
import sys
import zipfile

from tools import offerwatch_catch_origin as seller

from . import catch_origin as lab

ROOT = lab.ROOT
ARCHIVE = "OfferWatch-Origin.zip"
OUT = ROOT / "artifacts" / ARCHIVE
PAGE = ROOT / "docs/catch-origin.ko.html"
GUIDE = ROOT / "pilot/catch-origin.ko.md"


def example_csv():
    values = ["09:00", "12:02", "13:00", "14:00", "19:00"]
    times = ["2026-05-02T" + x + ":00+09:00" for x in values]
    return lab.schedule(
        [
            (n, times[i], times[i + 1], ref)
            for i, (n, ref) in enumerate(
                [(3, "Spring"), (4, "Afternoon"), (4, "Evening"), (7, "Evening")]
            )
        ]
    )


def package():
    contents = {
        "__main__.py": b"from tools.offerwatch_catch_origin import main\nmain()\n",
        "tools/__init__.py": b"",
        "START.ko.md": GUIDE.read_bytes(),
        "CAFE24.ko.md": (ROOT / "pilot/catch-bridge-cafe.ko.md").read_bytes(),
        "calendar.csv": example_csv(),
    }
    for module in ("bridge", "bridge_cafe", "bridge_cli", "origin", "origin_mcp"):
        filename = f"tools/offerwatch_catch_{module}.py"
        contents[filename] = (ROOT / filename).read_bytes()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zipfile_out:
        for name, data in contents.items():
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            zipfile_out.writestr(info, data)
    return buf.getvalue()


def render(kit):
    data = json.loads(lab.FILE.read_bytes())
    lab.CHECK(data.pop("sources") == lab.signature())
    data["audit"] = seller.audit("shop1", 1, example_csv())
    page = (ROOT / "tools/catch-origin.html").read_text()
    browser = (ROOT / "tools/catch-origin-page.js").read_text()
    script = seller.agent.encode(data).decode()
    lab.CHECK("<" not in script and "</script" not in browser)
    for slot, value in (
        ("__DATA__", script),
        ("__CODE__", browser),
        ("__KIT__", base64.b64encode(kit).decode()),
        ("__CSV__", base64.b64encode(example_csv()).decode()),
        ("__GUIDE__", base64.b64encode(GUIDE.read_bytes()).decode()),
    ):
        lab.CHECK(page.count(slot) == 1)
        page = page.replace(slot, value)
    return page.encode()


def main():
    lab.CHECK(sys.argv[1:] in ([], ["--write"]))
    kit = package()
    html = render(kit)
    if sys.argv[1:]:
        OUT.parent.mkdir(exist_ok=True)
        OUT.write_bytes(kit)
        PAGE.write_bytes(html)
    lab.CHECK(PAGE.read_bytes() == html)
    for f in (OUT, ROOT / ARCHIVE):
        if f.is_file():
            lab.CHECK(f.read_bytes() == kit)
    print("Validated merchant and agent package", len(kit))


if __name__ == "__main__":
    main()

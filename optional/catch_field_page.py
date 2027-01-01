"""Generate a portable foreground watcher plus an offline factorial demonstration."""

import base64
import io
import json
import sys
import zipfile

from . import catch_field_repeat as repeat
from . import catch_field_scale as scale

run = repeat.run
ROOT = run.ROOT
GUIDE = ROOT / "pilot/catch-field.ko.md"
ARCHIVE = "OfferWatch-Field.zip"
OUT = ROOT / "artifacts" / ARCHIVE
PAGE = ROOT / "docs/catch-field.ko.html"


def package():
    files = {
        "__main__.py": b"from tools.offerwatch_catch_field_cli import main\nmain()\n",
        "tools/__init__.py": b"",
        "START.ko.md": GUIDE.read_bytes(),
    }
    for suffix in (
        "bridge",
        "origin_mcp",
        "delta",
        "delta_cli",
        "delta_mcp",
        "field",
        "field_cases",
        "field_probe",
        "field_watch",
        "field_cli",
    ):
        f = f"tools/offerwatch_catch_{suffix}.py"
        files[f] = (ROOT / f).read_bytes()
    for label in run.app.LABELS:
        files[
            "samples/" + label + (".html" if label.startswith("html") else ".json")
        ] = run.app.render(run.cases.fixture("rank10")[1], label)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        for name, raw in files.items():
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, raw)
    return stream.getvalue()


def payload():
    inputs = json.loads(scale.FILE.read_bytes())
    scale.verify(inputs)
    return {
        "trials": inputs["trials"],
        "screens": repeat.read(),
        "targets": sorted(run.cases.TARGET),
        "snapshots": {
            k: base64.b64encode(
                run.app.render(run.cases.fixture("rank10")[1], k)
            ).decode()
            for k in run.app.LABELS
        },
    }


def render(kit):
    html = (ROOT / "tools/catch-field.html").read_text()
    code = (ROOT / "tools/catch-field-page.js").read_text()
    data = run.agent.encode(payload()).decode()
    run.need("<" not in data and "</script" not in code)
    for mark, raw in (
        ("__KIT__", base64.b64encode(kit).decode()),
        ("__GUIDE__", base64.b64encode(GUIDE.read_bytes()).decode()),
        ("__LAB__", data),
        ("__CLIENT__", code),
    ):
        run.need(html.count(mark) == 1)
        html = html.replace(mark, raw)
    return html.encode()


def main():
    run.need(sys.argv[1:] in ([], ["--write"]))
    kit = package()
    html = render(kit)
    if sys.argv[1:]:
        OUT.parent.mkdir(exist_ok=True)
        OUT.write_bytes(kit)
        PAGE.write_bytes(html)
    run.need(PAGE.read_bytes() == html)
    for path in (OUT, ROOT / ARCHIVE):
        if path.is_file():
            run.need(path.read_bytes() == kit)
    print("Verified merchant markup, display data and watcher", len(kit))


if __name__ == "__main__":
    main()

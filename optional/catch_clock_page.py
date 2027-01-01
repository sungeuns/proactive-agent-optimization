"""Build an offline comparison with a portable, deterministic test kit."""

import base64
import hashlib
import io
import json
import sys
import zipfile

from .catch_clock_retail import OUT, ROOT, check, validate

HTML = ROOT / "docs/catch-clock.ko.html"
KIT = "OfferWatch-Priority.zip"
PIN = "07580dceb48c6237ece794f01b303a546cd21cd3046e8acc13aa32d8225a3edd"


def render():
    read = lambda p: (ROOT / p).read_text()
    evidence = OUT.read_bytes()
    check(hashlib.sha256(evidence).hexdigest() == PIN)
    data = validate(json.loads(evidence))
    reduced = {k: b["total"]["arms"] for k, b in data.items() if k != "sources"}
    template = read("tools/catch-clock.html")
    for k, v in {
        "__CORE__": read("tools/catch-clock.js"),
        "__INPUT__": read("tools/offerwatch_catch_clock.cjs"),
        "__UI__": read("tools/catch-clock-page.js"),
        "__EVIDENCE__": json.dumps(reduced, separators=(",", ":")),
    }.items():
        check(template.count(k) == 1 and "</script" not in v)
        template = template.replace(k, v)
    check(template.count("__KIT__") == 1)
    f = io.BytesIO()
    with zipfile.ZipFile(f, "w") as z:
        for path, content in {
            "START.ko.md": read("pilot/catch-clock.ko.md"),
            "open.html": template.replace("__KIT__", "").replace(
                'id="kit"', 'id="kit" hidden'
            ),
            "tools/catch-clock.js": read("tools/catch-clock.js"),
            "tools/offerwatch_catch_clock.cjs": read(
                "tools/offerwatch_catch_clock.cjs"
            ),
        }.items():
            item = zipfile.ZipInfo(path)
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            z.writestr(item, content.encode())
    archive = f.getvalue()
    return template.replace(
        "__KIT__", base64.b64encode(archive).decode()
    ).encode(), archive


def main():
    check(sys.argv[1:] in ([], ["--write"]))
    page, kit = render()
    path = ROOT / "artifacts" / KIT
    if sys.argv[1:]:
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(kit)
        HTML.write_bytes(page)
    check(HTML.read_bytes() == page)
    for file in (path, ROOT / KIT):
        if file.is_file():
            check(file.read_bytes() == kit)
    print("Verified retail exercise, embedded evidence and ZIP", len(kit))


if __name__ == "__main__":
    main()

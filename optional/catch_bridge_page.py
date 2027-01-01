"""Give the buyer and merchant a single, offline reproducible example."""

import base64
import io
import json
import sys
import zipfile

from tools import offerwatch_catch_bridge as agent
from tools import offerwatch_catch_bridge_cafe as cafe

from . import catch_bridge as lab
from . import catch_bridge_woo as woo

ROOT = lab.run.ROOT
PAGE = ROOT / "docs/catch-bridge.ko.html"
ARCHIVE = "OfferWatch-Episode.zip"
OUT = ROOT / "artifacts" / ARCHIVE
check = agent.check


def sources():
    before = agent.validate(cafe.demo())
    after = agent.read(agent.encode(before))
    after["at"] += 30
    after["offers"][0]["episode"] = "E2"
    check(agent.pick(before, "P1")["episode"] == "E1")
    later = agent.read(agent.encode(after))
    later["at"] += 10
    for board in (before, after, later):
        agent.validate(board)
    row = agent.pick(after, "P1")
    q = {k: row[k] for k in ("sku", "price", "end", "active", "episode")}
    q.update({k: after[k] for k in ("store", "channel", "currency")})
    checked = after["at"] * 1000 + 100
    q.update(fee=0, stock=True, checked_ms=checked)
    doc = json.loads(woo.FILE.read_bytes())
    woo.verify(doc)
    info = next(b for k, f, _, b in doc["trials"] if k == "pause" and not f)
    return {
        "before": before,
        "after": after,
        "later": later,
        "woo": agent.validate(woo.export(info)),
        "quote": {"ticket": 1, "quote": q, "now": checked + 25},
    }


def package():
    items = {
        "__main__.py": (ROOT / "tools/offerwatch_catch_bridge_cli.py").read_bytes(),
        "tools/__init__.py": b"",
        "START.ko.md": (ROOT / "pilot/catch-bridge.ko.md").read_bytes(),
        "CAFE24.ko.md": (ROOT / "pilot/catch-bridge-cafe.ko.md").read_bytes(),
    }
    for path in (
        "tools/offerwatch_catch_bridge.py",
        "tools/offerwatch_catch_bridge_cafe.py",
    ):
        items[path] = (ROOT / path).read_bytes()
    for k, obj in sources().items():
        items[k + ".json"] = agent.encode(obj) + b"\n"
    f = io.BytesIO()
    with zipfile.ZipFile(f, "w") as z:
        for name, data in items.items():
            item = zipfile.ZipInfo(name)
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            z.writestr(item, data)
    return f.getvalue()


def payload():
    verified = lab.audit(json.loads(lab.run.FILE.read_bytes()))
    trials = {}
    for case, measurements in verified.items():
        before, current = lab.run.boards(case, 1000)
        public, _ = lab.run.survey(case, 1000, 0)
        second, _ = lab.run.survey(case, 1000, 1)
        trials[case] = {
            "initial": before["offers"][0],
            "shown": [public["offers"][0], second["offers"][0]],
            "actual": current["offers"][0],
            "rows": measurements,
        }
    return {
        "cases": trials,
        "primary": lab.run.CASES,
        "extra": lab.run.FAULTS,
        "examples": sources(),
    }


def page(kit):
    page = (ROOT / "tools/catch-bridge.html").read_text()
    code = (ROOT / "tools/catch-bridge-page.js").read_text()
    evidence = agent.encode(payload()).decode()
    check("<" not in evidence and "</script" not in code)
    for slot, text in (
        ("__KIT__", base64.b64encode(kit).decode()),
        (
            "__GUIDE__",
            base64.b64encode((ROOT / "pilot/catch-bridge.ko.md").read_bytes()).decode(),
        ),
        ("__DATA__", evidence),
        ("__CLIENT__", code),
    ):
        check(page.count(slot) == 1)
        page = page.replace(slot, text)
    return page.encode()


def main():
    check(sys.argv[1:] in ([], ["--write"]))
    kit = package()
    html = page(kit)
    if sys.argv[1:]:
        OUT.parent.mkdir(exist_ok=True)
        OUT.write_bytes(kit)
        PAGE.write_bytes(html)
    check(PAGE.read_bytes() == html)
    for f in [OUT, ROOT / ARCHIVE]:
        if f.is_file():
            check(f.read_bytes() == kit)
    print("Validated device, exports and offline viewer", len(kit))


if __name__ == "__main__":
    main()

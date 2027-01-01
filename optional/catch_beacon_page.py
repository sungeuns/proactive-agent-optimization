"""Rebuild the offline comparison and an executable local kit with embedded fixtures."""

import base64
import io
import json
import sys
import zipfile

from tools import offerwatch_catch_beacon_cli as cli

from . import catch_beacon_live as live
from . import catch_beacon_race as race

ROOT, need, lab, replay = live.ROOT, live.need, live.lab, live.replay
GUIDE = ROOT / "pilot/catch-beacon.ko.md"
PAGE = ROOT / "docs/catch-beacon.ko.html"
ARCHIVE = "OfferWatch-FreshCheck.zip"
OUT = ROOT / "artifacts" / ARCHIVE


def package():
    files = {
        "__main__.py": b"from tools.offerwatch_catch_beacon_cli import main\nraise SystemExit(main())\n",
        "tools/__init__.py": b"",
        "START.ko.md": GUIDE.read_bytes(),
        "MCP.ko.md": (ROOT / "pilot/catch-beacon-mcp.ko.md").read_bytes(),
        "WOO.ko.md": (ROOT / "pilot/catch-beacon-woo.ko.md").read_bytes(),
        lab.PLUGIN.name: lab.PLUGIN.read_bytes(),
    }
    for suffix in (
        "ledger_watch",
        "beacon",
        "beacon_flow",
        "beacon_retry",
        "beacon_cli",
        "beacon_mcp",
    ):
        name = f"tools/offerwatch_catch_{suffix}.py"
        files[name] = (ROOT / name).read_bytes()
    policy, offer = cli.example(4102444800000)
    head = cli.b.head(offer)
    for name, doc in (
        ("policy", policy),
        ("offer", offer),
        ("head", head),
        ("plan", cli.b.envelope(head, offer)),
    ):
        files[name + ".json"] = lab.ledger.encode(doc) + b"\n"
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        for name, raw in files.items():
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, raw)
    return stream.getvalue()


def payload():
    def read(path):
        return json.loads(path.read_bytes())

    data = replay.verify(read(replay.OUT))
    return {
        "cards": live.verify(read(live.FILE)),
        "traffic": lab.verify(read(lab.FILE))["traffic"],
        "race": race.verify(read(race.FILE))["change"],
        "cases": {
            s: {
                m: {
                    k: dict(replay.aggregate(data, s, m, k)) for k in replay.woo.INTENTS
                }
                for m in replay.flow.STRATEGIES
            }
            for s in replay.SCENES
        },
        "prices": [
            replay.woo.price(e, 1)["total"] if e[-1] else None
            for e in replay.woo.CALENDAR[: live.N]
        ],
    }


def render(kit):
    html = (ROOT / "tools/catch-beacon.html").read_text()
    code = (ROOT / "tools/catch-beacon-page.js").read_text()
    data = cli.ledger.encode(payload())
    need("<" not in data and "</script" not in code)
    for mark, raw in (
        ("__KIT__", base64.b64encode(kit).decode()),
        ("__GUIDE__", base64.b64encode(GUIDE.read_bytes()).decode()),
        ("__LAB__", data),
        ("__CLIENT__", code),
    ):
        need(html.count(mark) == 1)
        html = html.replace(mark, raw)
    return html.encode()


def main():
    need(sys.argv[1:] in ([], ["--write"]))
    kit = package()
    html = render(kit)
    if sys.argv[1:]:
        OUT.parent.mkdir(exist_ok=True)
        OUT.write_bytes(kit)
        PAGE.write_bytes(html)
    need(PAGE.read_bytes() == html)
    for p in (OUT, ROOT / ARCHIVE):
        if p.is_file():
            need(p.read_bytes() == kit)
    print("Verified page, CLI, public plugin and MCP preview", len(kit))


if __name__ == "__main__":
    main()

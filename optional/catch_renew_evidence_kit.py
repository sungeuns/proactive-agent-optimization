"""Create the two-file pilot. No customer or test-system IDs in the demo."""

import base64
import re
import sys

from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import compact, need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-ReceiptProof.zip"
PAGE = ROOT / "docs/renew-evidence.ko.html"
PREFIX = "examples/renew-evidence/"
SCRIPTS = ["offerwatch_renew_dispatch_field.js", "offerwatch_renew_evidence.js"]


def sample():
    units, observations = [], []
    for arm in ("A", "B"):
        for i in range(20):
            uid, attempt = f"CASE{arm}{i:03}", f"SEND{arm}{i:03}"
            units.append([uid, arm, 2000, None, 99000])
            events = [[attempt, "MESSAGE_ACCEPTED"]]
            if i != 8:
                events.append([attempt, "MESSAGE_DELIVERED"])
            frames = []
            for t in range(-100, 2401, 50):
                show = arm == "B" or i >= 10
                if arm == "A" and i == 9:
                    show = t < 1250
                frames.append([t, 99000 if show and 500 <= t <= 1550 else 0])
            if arm == "B" and i == 0:
                frames = []
            cart = [490 if arm == "B" and i == 1 else 350, 99000]
            observations.append([uid, cart, 50, frames, events])
    return [[1, "TRIAL001", units], [1, "TRIAL001", observations]]


def page(data, kit=None):
    text = source(PREFIX + "template.html").decode()
    if not kit:
        text = re.sub(r"<footer>.*?</footer>", "", text, flags=re.DOTALL)
        text = re.sub(r'<button id="kit".*?</button>', "", text)
        need("href=" not in text)
    bundle = base64.b64encode(kit or b"").decode()
    for key, body in {
        "TOOLS": "\n".join(source("tools/" + n).decode() for n in SCRIPTS),
        "DEMO": f'const data = {compact(data)};\nconst bundle = "{bundle}";',
        "UI": source(PREFIX + "ui.js").decode(),
    }.items():
        marker = f"/* {key} */"
        need(text.count(marker) == 1 and "</script" not in body.lower())
        text = text.replace(marker, body)
    return text.encode()


def bundle(data):
    return _zip(
        {
            "시작.ko.md": source("pilot/renew-evidence.ko.md"),
            "renew-evidence-join.ko.md": source("pilot/renew-evidence-join.ko.md"),
            "catch_renew_evidence_join.py": source(
                "optional/catch_renew_evidence_join.py"
            ),
            "실습.html": page(data),
            "store.json": compact(data[0]).encode(),
            "evidence.json": compact(data[1]).encode(),
            "check.cjs": source("tests/renew-evidence-agent.cjs"),
            **{
                n: source("tools/" + n)
                for n in SCRIPTS + ["offerwatch_renew_evidence.cjs"]
            },
        }
    )


def main():
    data = sample()
    archive = bundle(data)
    html = page(data, archive)
    if sys.argv[1:] == ["--write"]:
        KIT.parent.mkdir(exist_ok=True)
        KIT.write_bytes(archive)
        PAGE.write_bytes(html)
    need(PAGE.read_bytes() == html)
    for p in (KIT, ROOT / KIT.name):
        if p.exists():
            need(p.read_bytes() == archive)
    print(KIT.name, len(archive), sha(html))


if __name__ == "__main__":
    main()

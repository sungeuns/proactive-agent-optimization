"""Reuse the command crash points with keyed inbox presentation and a screen receipt."""

import json
import subprocess
import tempfile
from hashlib import sha256
from pathlib import Path

from tools import offerwatch_renew_firstreturn as app
from tools import offerwatch_renew_firstreturn_inbox as inbox

from . import catch_renew_firstreturn_crash as lab

ROOT = lab.ROOT
PLAN = ROOT / "research/catch-renew-firstreturn-inbox-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-firstreturn-inbox.json"
LAB = ROOT / "artifacts/ow-firstreturn"
SCREEN = lab.SCREEN.replace(
    "main.appendChild(card);",
    """
        const id='demo-bag-'+obj.version;
        const old=document.getElementById(id);
        if(old){
          if(old.textContent!==card.textContent)throw Error("different card");
        }else{
          card.id=id;
          main.appendChild(card);
        }
""",
)


def sources():
    return {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (
            PLAN,
            lab.CLI,
            Path(lab.__file__).resolve(),
            Path(inbox.__file__).resolve(),
            Path(__file__).resolve(),
        )
    }


def capture():
    LAB.mkdir(exist_ok=True, parents=True)
    doc = {"sources": sources(), "rows": []}
    with (
        tempfile.TemporaryDirectory(dir=LAB) as folder,
        subprocess.Popen(
            ["node", "-e", SCREEN], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as p,
    ):

        def screen(obj):
            p.stdin.write(lab.encode(obj))
            p.stdin.flush()
            return lab.read(p.stdout)

        try:
            doc["browser"] = lab.read(p.stdout)
            for i, stage in enumerate(lab.STAGES + lab.STAGES[::-1]):
                db = Path(folder) / f"{i}.db"
                raw = lab.run(db, stage, screen)
                # New synthetic confirmation for the same product and exact amount.
                req = {
                    "page": raw["page"],
                    "quote": lab.QUOTE | {"validUntil": 2400},
                    "now": 2100,
                }
                result = inbox.review(db, **req)
                card = result["card"]
                message = {
                    "status": "card",
                    "amount": card["amount"],
                    "version": card["version"],
                }
                first = screen(message)
                next_one = inbox.review(db, **(req | {"now": 2150}))
                lab.need(next_one == result)
                repeat = screen(message)
                # A fresh screen has lost its knowledge of pre-ack displays.
                lab.need(screen(None) == [])
                reopened = screen(message)
                saved = inbox.review(db, **(req | {"now": 2200}), displayed=card)
                after = inbox.review(db, **(req | {"now": 2250}))
                lab.need(screen(None) == [])
                final = screen(after)
                doc["rows"].append(
                    {
                        "stage": stage,
                        "exit": raw["exit"],
                        "before": raw["final"],
                        "result": result,
                        "first": first,
                        "repeat": repeat,
                        "reopened": reopened,
                        "saved": saved,
                        "after": after,
                        "final": final,
                    }
                )
                print(
                    stage,
                    len(raw["final"]),
                    len(first),
                    len(repeat),
                    len(reopened),
                    len(final),
                    flush=True,
                )
        finally:
            p.stdin.close()
            try:
                p.wait(timeout=8)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        lab.need(p.returncode == 0)
    app.need(doc["sources"] == sources())
    return doc


if __name__ == "__main__":
    raw = (json.dumps(capture(), indent=2) + "\n").encode()
    path = LAB / (sha256(raw).hexdigest() + ".json")
    path.write_bytes(raw)
    print(path.relative_to(ROOT))

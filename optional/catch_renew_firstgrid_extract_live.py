"""Local-only FirstGrid pages in isolated OpenClaw and Hermes sandboxes."""

import json
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstgrid as grid

from . import catch_renew_firstbadge_extract_live as reader

ROOT = reader.ROOT
WORK = ROOT / "artifacts/ow-firstgrid-extract"
PLAN = ROOT / "research/catch-renew-firstgrid-extract-plan.ko.md"
MODES = reader.MODES
CAPS = reader.CAPS
need = reader.need
sha = reader.sha
# Each browser result includes the extracted text and digests of each DOM script.
# These digests are checked against deterministic copies before parsing JSON.
BROWSER = '''
import hashlib
import json
from pathlib import Path
rows=[]
for html in json.loads(Path("/tmp/batch.json").read_text()):
    js("window.gridSource = ''; true")
    for i in range(0,len(html),8000):
        js("window.gridSource += " + json.dumps(html[i:i+8000],ensure_ascii=False) + "; true")
    js("document.open();document.write(window.gridSource);document.close();true")
    row=js("""({
        text:document.body.innerText,
        ld:[...document.querySelectorAll('script[type="application/ld+json"]')].map(el=>el.textContent)
    })""")
    row["ld"]=[hashlib.sha256(s.encode()).hexdigest() for s in row["ld"]]
    row["page"]=hashlib.sha256(html.encode()).hexdigest()
    rows.append(row)
print(json.dumps(rows,ensure_ascii=False))
'''


def sources():
    files = [
        PLAN,
        Path(__file__),
        Path(grid.__file__),
        Path(reader.__file__),
        reader.WORKER,
        Path(reader.hermes_times.__file__),
        Path(reader.skill_openclaw.__file__),
    ]
    return {
        str(path.resolve().relative_to(ROOT)): sha(path.read_bytes()) for path in files
    }


def offers(count):
    return [
        {
            "id": 701 + i,
            "sku": "OW-D" if not i else f"OW-D{i - 1}",
            "name": "모닝 캔버스 가방 " + ("모래색", "남색", "회색", "회색")[i % 4],
            "price": (105000, 119900, 105000, 110000, 110001)[i % 5],
            "stock": i % 3 != 1,
            "start": 1798693000 + i % 7,
            "stop": 1798693600 + 61 * i,
        }
        for i in range(count)
    ]


def fixtures():
    for count in (1, 8, 24, 100):
        for direction in ("front", "back") if count > 1 else ("front",):
            rows = offers(count)
            if direction == "back":
                rows.reverse()
            for mode in ("plain", "linked"):
                yield f"{count}/{direction}/{mode}", rows, grid.render(rows, mode)
    rows = offers(24)
    linked = grid.render(rows, "linked")
    row = rows[0]
    for field, new in (
        ("price", 118000),
        ("stock", False),
        ("stop", row["stop"] - 50),
        ("sku", "OW-DD"),
    ):
        other = [row | {field: new}, *rows[1:]]
        yield (
            f"edit/graph/{field}",
            rows,
            linked.replace(grid.graph(rows), grid.graph(other)),
        )
        yield (
            f"edit/text/{field}",
            rows,
            linked.replace(grid.article(row), grid.article(other[0])),
        )
    # A duplicate SKU after a long gap can look unique in a clipped first response.
    other = row | {"price": 118000}
    yield (
        "edit/graph/duplicate",
        rows,
        linked.replace(grid.graph(rows), grid.graph([*rows, other])),
    )
    yield (
        "edit/text/duplicate",
        rows,
        linked.replace(grid.FOOTER, grid.article(other) + grid.FOOTER),
    )
    changed = [other, *rows[1:]]
    yield "edit/both/price", rows, grid.render(changed, "linked")


def measure():
    WORK.mkdir(exist_ok=True, parents=True)
    sig = sources()
    frames = list(fixtures())
    pages = [body for _, _, body in frames]
    texts = {}

    def add(value):
        if value is None:
            return None
        need(type(value) is str and len(value) > 0)
        key = sha(value)
        need(texts.setdefault(key, value) == value)
        return key

    doc = {
        "sources": sig,
        "versions": {
            "hermes": reader.hermes_times.COMMIT,
            "harness": reader.hermes_times.HARNESS,
            "openclaw": reader.skill_openclaw.VERSION,
        },
        "pages": [
            {
                "name": name,
                "source": sha(html),
                "bytes": len(html.encode()),
                "protected": sha(reader.locked(html)),
                "fetch": [],
            }
            for name, _, html in frames
        ],
        "texts": texts,
    }
    print("frames", len(pages), flush=True)
    with patch.object(reader, "WORK", WORK):
        response = reader.openclaw(pages)
        doc["versions"]["node"] = response["node"]
        for obs in response["out"]:
            ref = doc["pages"][obs.pop("i")]
            need(obs.pop("bytes") == ref["bytes"] and obs["gets"] == 1)
            need(obs.pop("actual") == obs["mode"])
            for key in ("text", "saved"):
                obs[key] = add(obs[key])
            ref["fetch"].append(obs)
        print("fetch", len(response["out"]), flush=True)
        with patch.object(reader, "HERMES", BROWSER):
            browser = reader.hermes(pages)
        doc["versions"]["browser"] = browser["browser"]
        for ref, obs in zip(doc["pages"], browser["rows"], strict=True):
            need(obs.pop("page") == ref["protected"])
            obs["text"] = add(obs["text"])
            ref["dom"] = obs
        print("dom", len(browser["rows"]), flush=True)
    need(sources() == sig and list(fixtures()) == frames)
    return doc


if __name__ == "__main__":
    payload = (
        json.dumps(measure(), ensure_ascii=False, separators=(",", ":")) + "\n"
    ).encode()
    dest = WORK / (sha(payload) + ".json")
    dest.write_bytes(payload)
    print(dest.relative_to(ROOT))

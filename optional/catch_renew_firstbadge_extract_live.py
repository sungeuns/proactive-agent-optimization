"""Offline-only OpenClaw and Hermes lab for synthetic, locally generated Woo pages."""

import hashlib
import json
import re
import tempfile
from pathlib import Path
from unittest.mock import patch

from . import hermes_times, skill_openclaw

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "artifacts/ow-firstbadge-extract"
INPUT = ROOT / "artifacts/ow-firstbadge/pages"
WORKER = Path(__file__).with_name("lead_agent.cjs")
PLAN = ROOT / "research/catch-renew-firstbadge-extract-plan.ko.md"
MODES = ("markdown", "text")
CAPS = (None, 4096, 1536)
HERMES = r'''
# Read a local snapshot, with inline scripts and asset requests blocked.
import hashlib
import json
from pathlib import Path
rows=[]
for html in json.loads(Path("/tmp/batch.json").read_text()):
    js("window.badgeSource = ''; true")
    for i in range(0,len(html),10000):
        js("window.badgeSource += " + json.dumps(html[i:i+10000],ensure_ascii=False) + "; true")
    js("document.open();document.write(window.badgeSource);document.close();true")
    row=js("""(()=>{
      const text=document.body.innerText;
      const lines=text.split(String.fromCharCode(10));
      const related=lines.filter(l=>l.includes('공개 가격')||l.includes('상품 OW-')).map(l=>l.trim());
      const nodes=[...document.querySelectorAll('[data-ow-history]')];
      return {
        length:Array.from(text).length,
        lines:related,
        containsCurrent:text.includes('105,000') || text.includes('105000'),
        nodes:nodes.map(el=>[el.getAttribute('data-ow-history'),el.innerText])
      }
    })()""")
    row["sha"]=hashlib.sha256(html.encode()).hexdigest()
    rows.append(row)
print(json.dumps(rows,ensure_ascii=False))
'''


def need(x):
    if not x:
        raise ValueError("Unexpected reader input or output")


def sha(raw):
    return hashlib.sha256(raw if isinstance(raw, bytes) else raw.encode()).hexdigest()


def sources():
    return {
        str(p.relative_to(ROOT)): sha(p.read_bytes())
        for p in (
            Path(__file__).resolve(),
            PLAN,
            WORKER,
            Path(hermes_times.__file__).resolve(),
            Path(skill_openclaw.__file__).resolve(),
        )
    }


def openclaw(pages):
    with tempfile.TemporaryDirectory(dir=WORK) as temp:
        tool = Path(temp).resolve()
        payload = {
            "pages": [
                {"path": "/product", "media": "text/html", "body": html}
                for html in pages
            ],
            "modes": MODES,
            "limits": CAPS,
        }
        (tool / "inputs.json").write_text(json.dumps(payload))
        with (
            patch.object(skill_openclaw, "SKILL", tool),
            patch.object(skill_openclaw, "FILES", ("inputs.json",)),
            patch.object(skill_openclaw, "WORKER", WORKER),
        ):
            return skill_openclaw.measure()


def locked(page):
    policy = """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-eval'; style-src 'unsafe-inline'">"""
    result, n = re.subn(
        "(<head[^>]*>)", lambda m: m[1] + policy, page, count=1, flags=re.IGNORECASE
    )
    need(n == 1)
    return result


def hermes(pages):
    src = Path(hermes_times.__file__).read_text()
    marker = hermes_times.TOOLS
    need(src.count(marker) == 1)
    with tempfile.TemporaryDirectory(dir=WORK) as temp:
        path = Path(temp) / "child.py"
        path.write_text(src.replace(marker, HERMES))
        with patch.object(hermes_times, "__file__", str(path)):
            return hermes_times._capture([locked(p) for p in pages])


LAYOUTS = ("original", "long", "front", "tail")
FORMS = ("plain", "attribute", "label", "both")
STATES = ("again", "same")
EXTRA = ("other", "nearby", "duplicate", "mismatch", "competing")
PRICE = {"again": 120000, "same": 104000}
BLOCK = re.compile(r"""<p\b(?=[^>]*\bclass=['"]ow-history['"])([^>]+)>([^<]*)</p>""")
ARTICLE = "".join(
    f"<p>{i + 1}. {story}</p>"
    for i in range(40)
    for story in (
        "가방을 선택할 때는 평소에 자주 사용하는 소지품과 가방의 크기를 비교해 보세요. 안쪽 칸에는 얇은 공책과 간단한 필기구를 넣어 두기 좋습니다.",
        "부드러운 천에 물을 약간 묻혀서 오염이 생긴 부분을 닦아 주세요. 통풍이 잘 되는 곳에서 말리면 일상생활에서 오랫동안 사용할 수 있습니다.",
    )
)


def path_label(state, sku="OW-D"):
    return f"상품 {sku} · 공개 가격 1~3회 (과거순) 105,000원 → {PRICE[state]:,}원 → 105,000원"


def variants(page, state):
    from html import unescape

    (found,) = BLOCK.finditer(page)
    opening, visible = found.groups()
    need(unescape(visible) == path_label(state))
    full = found[0]
    label = '<p class="ow-history">' + visible + "</p>"
    attribute = "<p" + opening + "></p>"
    other = full.replace("OW-D", "OW-D0")
    flip = "same" if state == "again" else "again"
    opposite = full.replace(str(PRICE[state]), str(PRICE[flip])).replace(
        f"{PRICE[state]:,}", f"{PRICE[flip]:,}"
    )
    need(path_label(flip) in unescape(opposite))
    # Inject all synthetic controls in the same anchor, leaving the rest of the theme in place.
    anchor = page.index("</form>", found.end()) + len("</form>")
    need(found.end() <= anchor < page.index("</main>", anchor))

    def compose(before="", first="", last="", long=False):
        extra = (
            "<article><h2>상품 안내</h2>" + first + ARTICLE + last + "</article>"
            if long
            else ""
        )
        return (
            page[: found.start()]
            + before
            + page[found.end() : anchor]
            + extra
            + page[anchor:]
        )

    need(compose(full) == page)
    for name, tag in zip(FORMS, ("", attribute, label, full), strict=True):
        yield f"original/{name}", compose(tag)
        yield f"long/{name}", compose(tag, long=True)
        yield f"front/{name}", compose(first=tag, long=True)
        yield f"tail/{name}", compose(last=tag, long=True)
    yield "extra/other", compose(other)
    yield "extra/nearby", compose(other + full)
    yield "extra/duplicate", compose(full + opposite)
    yield (
        "extra/mismatch",
        compose(full.replace(f"{PRICE[state]:,}", f"{PRICE[flip]:,}")),
    )
    yield "extra/competing", compose(full, opposite, long=True)


NATIVE = ("plain", "again", "same", "filtered", "body", "stale")


def fixtures():
    paths = {
        f"native/{name}": (INPUT / f"{name}.html").read_bytes().decode()
        for name in NATIVE
    }
    ref = paths["native/plain"]
    need("공개 가격" not in ref and "data-ow-history" not in ref)
    pivot = (
        ref.index("</p></div>", ref.index('class="wp-block-post-excerpt__excerpt"')) + 4
    )
    (tag,) = BLOCK.finditer(paths["native/body"])
    for state in STATES:
        badge = (
            tag[0]
            .replace("104000", str(PRICE[state]))
            .replace("104,000", f"{PRICE[state]:,}")
        )
        page = ref[:pivot] + badge + ref[pivot:]
        for key, body in variants(page, state):
            paths[f"{state}/{key}"] = body
    return paths


def excerpts(text):
    lines = [
        s.strip() for s in text.splitlines() if "공개 가격" in s or "상품 OW-" in s
    ]
    return {
        "sha": sha(text),
        "length": len(text),
        "containsCurrent": "105,000" in text or "105000" in text,
        "lines": lines,
    }


def capture():
    WORK.mkdir(exist_ok=True, parents=True)
    sig = sources()
    frames = fixtures()
    pages = list(frames.values())
    doc = {
        "sources": sig,
        "hermes": hermes_times.COMMIT,
        "harness": hermes_times.HARNESS,
        "openclaw": skill_openclaw.VERSION,
        "pages": [
            {
                "name": name,
                "bytes": len(html.encode()),
                "source": sha(html),
                "protected": sha(locked(html)),
            }
            for name, html in frames.items()
        ],
    }
    print("Frames", len(pages), flush=True)
    raw = openclaw(pages)
    doc["node"] = raw["node"]
    for obs in raw["out"]:
        rec = doc["pages"][obs["i"]]
        need(rec["bytes"] == obs["bytes"] and obs["gets"] == 1)
        obs.pop("i")
        obs.pop("bytes")
        obs.pop("actual")
        for field in ("text", "saved"):
            text = obs[field]
            obs[field] = excerpts(text) if text else None
        rec.setdefault("fetch", []).append(obs)
    print("OpenClaw", len(raw["out"]), flush=True)
    raw = hermes(pages)
    doc["browser"] = raw["browser"]
    for rec, obs in zip(doc["pages"], raw["rows"], strict=True):
        need(obs["sha"] == rec["protected"])
        rec["dom"] = obs
    need(sig == sources() and fixtures() == frames)
    return doc


if __name__ == "__main__":
    payload = (
        json.dumps(capture(), ensure_ascii=False, separators=(",", ":")) + "\n"
    ).encode()
    output = WORK / (sha(payload) + ".json")
    output.write_bytes(payload)
    print(output.relative_to(ROOT))

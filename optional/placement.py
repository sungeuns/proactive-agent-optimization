"""Controlled OpenClaw extraction of official WooCommerce product templates."""

import argparse
import base64
import hashlib
import importlib.util
import json
import shutil
import tempfile
import zlib
from collections import Counter
from html.parser import HTMLParser
from itertools import product
from pathlib import Path

from optional import skill_openclaw
from optional.woo import runtime
from tools import sale_card

REPORT = runtime.ROOT / "results/placement.json"


def private_copy(module):
    spec = importlib.util.spec_from_file_location("isolated_lab", module.__file__)
    lab = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lab)
    return lab


def render(cases):
    lab = private_copy(runtime)
    with tempfile.TemporaryDirectory() as temp:
        lab.HERE = Path(temp)
        for name in ("fixture.php", "patch.php"):
            shutil.copyfile(runtime.HERE / name, lab.HERE / name)
        shutil.copyfile(Path(__file__).with_suffix(".php"), lab.HERE / "placement.php")
        template = (runtime.HERE / "bootstrap.php").read_text()
        marker = "require __DIR__.'/fixture.php';\now_reply(ow_fixture"
        if template.count(marker) != 1:
            raise ValueError("Unexpected WooCommerce harness")
        (lab.HERE / "bootstrap.php").write_text(
            template.replace(
                marker,
                "if ($role==='placement') require __DIR__.'/placement.php';\n" + marker,
            )
        )
        with lab.store(bytecode=True) as ask:
            versions = ask("versions")
            ask(
                "seed",
                items=[
                    {"sku": "LAMP-1", "price": 95000, "regular": 125000},
                    {"sku": "LAMP-2", "price": 87000},
                ],
            )
            bodies = ask("placement", cases=cases)["pages"]
            if ask("orders")["count"] != 0:
                raise ValueError("Unexpected order")
        return versions, bodies


LIMITS = (4096, 32768)
MODES = ("text", "markdown")
TARGET = {
    "sku": "LAMP-1",
    "identifier": "event-4",
    "price": "95000",
    "priceCurrency": "KRW",
    "validFrom": "2026-01-01T00:00:00Z",
    "validThrough": "2030-01-31T09:00:00Z",
}
OTHER = dict(TARGET, sku="LAMP-10", identifier="event-40", price="92000")
CONFLICT = dict(TARGET, validThrough="2030-01-31T08:00:00Z")
POSITIONS = ("short", "front", "end", "repeat", "marked")
CONTROLS = ("absent", "other", "nearby", "conflict", "split", "apart")
SIZES = {"brief": 3, "medium": 15, "long": 75}
COPY = {
    "en": (
        "A warm reading light with three brightness settings and a removable shade.",
        "Place the base on a level surface next to the book. The angle of the shade changes the width of the light across the page.",
        "The switch sits just behind the base. Hold the switch for two seconds to return to the brightness level used last time.",
        "The diffuser and the shade ship in separate sleeves. Keep both sleeves if you plan to move the lamp to another room.",
        "The cable can exit either side of the base. Measure the distance between your outlet and the desk before choosing the lamp.",
        "Orders arrive in two parts in one carton. The box includes a short printed guide for replacing the shade and diffuser.",
    ),
    "ko": (
        "밝기를 세 단계로 바꿀 수 있는 독서등입니다. 갓은 분리해서 청소할 수 있습니다.",
        "받침은 책 옆의 평평한 곳에 놓아 주세요. 갓을 기울이는 정도에 따라 종이 위로 빛이 퍼지는 범위가 달라집니다. 책을 옮길 때 받침도 함께 옮겨 보세요.",
        "전원 버튼은 받침 뒤쪽에 있습니다. 버튼을 두 번 누르면 밝기가 바뀌고, 이 초 동안 길게 누르면 직전에 사용한 밝기로 돌아갑니다.",
        "빛을 고르게 퍼뜨리는 부품과 갓은 서로 다른 포장에 담겨 있습니다. 나중에 다른 방으로 옮길 계획이라면 두 포장재를 모두 보관해 주세요.",
        "전선은 받침의 양쪽 중 한쪽으로 뺄 수 있습니다. 설치 전에 콘센트와 책상 사이의 거리를 재고 전선을 놓을 공간을 확인해 주세요.",
        "한 상자 안에 두 부품을 따로 포장합니다. 갓을 교체할 때 따라 할 수 있는 그림 설명서가 들어 있습니다. 주문 전에 구성품을 확인해 주세요.",
    ),
    "ja": (
        "明るさを三段階で切り替えられる読書灯です。シェードを外してお手入れできます。",
        "本の横の平らな面に台を置いてください。シェードを傾けるとページに光が広がる範囲が変わります。机の奥行きに合わせて角度を調整してください。",
        "電源スイッチは台の後ろ側にあります。二回押すと明るさが変わり、二秒間長押しすると前回使っていた明るさに戻ります。",
        "光を均一に広げる部品とシェードは別々の袋に入っています。別の部屋に移動する予定がある場合は、両方の袋を保管してください。",
        "ケーブルは台の左右どちらからでも出せます。設置前にコンセントと机の距離を測り、ケーブルを通す場所を確かめてください。",
        "二つの部品を別々に包んで一箱に入れてお届けします。シェード交換の手順を画像で紹介した説明書が入っています。注文前に内容をご確認ください。",
    ),
}


def panel():
    for layout in sale_card.LAYOUTS:
        copy = COPY["ko" if layout == "revised" else layout]
        card = sale_card.render(TARGET, "plain", layout)
        other = sale_card.render(OTHER, "plain", layout)
        conflicting = sale_card.render(CONFLICT, "plain", layout)
        for size, count in SIZES.items():
            prose = [f"<p>{i + 1}. {copy[1 + (i % 5)]}</p>" for i in range(count)]
            modes = POSITIONS + CONTROLS if size == "long" else POSITIONS
            for position in modes:
                short = ["<p>" + copy[0] + "</p>"]
                body = list(prose)
                if position in ("short", "repeat", "split"):
                    short.append(card)
                if position in ("front", "conflict", "apart", "nearby"):
                    body.insert(0, card)
                if position in ("end", "repeat"):
                    body.append(card)
                if position == "marked":
                    body.insert(0, sale_card.render(TARGET, "both", layout))
                if position in ("other", "nearby"):
                    body.insert(0, other)
                if position in ("split", "apart"):
                    body.append(conflicting)
                if position == "conflict":
                    body.insert(1, conflicting)
                yield (
                    (layout, size, position),
                    {"short": "\n".join(short), "long": "\n".join(body)},
                )


def wrap(body):
    return (
        '<!doctype html><html><head><meta charset="utf-8"><title>Mori lighting</title></head>'
        "<body><header><nav>Lighting / Office / Desk lamps / Returns / Help</nav></header>"
        '<main class="site-main">'
        + body
        + "</main><footer>Dispatch on weekdays. Returns, parts and other questions at the service desk.</footer></body></html>"
    )


def fetch(pages):
    lab = private_copy(skill_openclaw)
    with tempfile.TemporaryDirectory() as temp:
        lab.SKILL = Path(temp).resolve()
        lab.FILES = ("pages.json",)
        lab.WORKER = Path(__file__).with_suffix(".cjs")
        payload = {"pages": pages, "limits": LIMITS, "modes": MODES}
        (lab.SKILL / "pages.json").write_text(json.dumps(payload))
        return lab.measure()


def measure():
    jobs = list(panel())
    versions, bodies = render([copy for _, copy in jobs])
    if len(bodies) != len(jobs):
        raise ValueError("Missing product")
    pages = [wrap(b) for b in bodies]
    pages += [
        wrap(sale_card.render(TARGET, "plain", layout)) for layout in sale_card.LAYOUTS
    ]
    captured = fetch(pages)
    return {"versions": versions, "pages": pages, "capture": captured}


TRANSITION = (18, 22, 26, 30, 34, 38, 44, 50)
MORE = ("fold", "fold_conflict", "linked")


def extra():
    controls = []
    support = []
    offset = (len(TRANSITION) + len(MORE)) * len(sale_card.LAYOUTS)
    original = dict(panel())
    for i, layout in enumerate(sale_card.LAYOUTS):
        common = original[layout, "long", "short"]
        paras = common["long"].splitlines()
        if len(paras) != 75:
            raise ValueError("Missing prose")
        for length in TRANSITION:
            controls.append(
                (
                    (layout, str(length), "short"),
                    dict(common, long="\n".join(paras[:length])),
                )
            )
        first = original[layout, "brief", "front"]
        rest = "\n".join(paras[3:])
        for name in MORE:
            if name == "linked":
                block = f'<p><a href="/product/{i + offset}">Full product guide</a></p>'
            else:
                card = (
                    sale_card.render(CONFLICT, "plain", layout)
                    if name == "fold_conflict"
                    else ""
                )
                block = (
                    "<details><summary>Full product guide</summary>"
                    + rest
                    + card
                    + "</details>"
                )
            controls.append(
                ((layout, "long", name), dict(first, long=first["long"] + "\n" + block))
            )
        support.append(
            ((layout, "long", "guide"), wrap("<article>" + rest + "</article>"))
        )
    return controls, support


def supplement():
    jobs, support = extra()
    versions, bodies = render([copy for _, copy in jobs])
    pages = [wrap(b) for b in bodies] + [body for _, body in support]
    return {"versions": versions, "pages": pages, "capture": fetch(pages)}


EXTRA = REPORT.with_name("placement-extra.json")
CARDS = {"T": TARGET, "C": CONFLICT, "O": OTHER}
SEQUENCES = {
    "absent": "",
    "other": "O",
    "nearby": "OT",
    "conflict": "TC",
    "split": "TC",
    "apart": "TC",
    "fold_conflict": "TC",
    "repeat": "TT",
    "guide": "",
}


class Paragraphs(HTMLParser):
    """The strong control knows the complete seller copy and reads paragraph text."""

    def __init__(self):
        super().__init__()
        self.blocks = []
        self.block = None

    def handle_starttag(self, tag, attrs):
        if tag == "p":
            self.block = []

    def handle_data(self, data):
        if self.block is not None:
            self.block.append(data)

    def handle_endtag(self, tag):
        if tag == "p" and self.block is not None:
            self.blocks.append("".join(self.block))
            self.block = None


def codes(lines):
    out = ""
    for line in lines:
        if " · " not in line:
            continue
        # Parse independently of the source layout before mapping the full
        # six-field tuple to a small identifier for the evidence table.
        values = sale_card.from_text(line)
        symbol = next((k for k, v in CARDS.items() if values == v), None)
        if symbol is None:
            raise ValueError("Unrecognized fixture facts")
        out += symbol
    return out


def full(page):
    parser = Paragraphs()
    parser.feed(page)
    parser.close()
    return codes(parser.blocks)


def select(sequence):
    matches = {symbol for symbol in sequence if CARDS[symbol]["sku"] == TARGET["sku"]}
    return matches.pop() if len(matches) == 1 else None


def labels(extended):
    if extended:
        cases, links = extra()
        return [key for key, _ in cases + links]
    return [key for key, _ in panel()] + [
        (layout, "brief", "alone") for layout in sale_card.LAYOUTS
    ]


def pack(raw):
    blob = json.dumps(raw, ensure_ascii=False).encode()
    return base64.b64encode(zlib.compress(blob, 9)).decode()


def unpack(blob):
    reader = zlib.decompressobj()
    raw = reader.decompress(base64.b64decode(blob, validate=True), 16 * 1024 * 1024)
    if not reader.eof or reader.unused_data:
        raise ValueError("Bad or oversized fixture")
    return json.loads(raw)


def require(ok):
    if not ok:
        raise ValueError("Changed placement evidence")


def analyze(blob, extended=False):
    data = unpack(blob)
    docs = labels(extended)
    pages = data["pages"]
    require(
        data["versions"]["wordpress"] == "7.2"
        and data["versions"]["woocommerce"] == "11.4.1"
    )
    raw = []
    for (_, _, pos), page in zip(docs, pages, strict=True):
        sequence = full(page)
        require(sequence == SEQUENCES.get(pos, "T"))
        raw.append(select(sequence))
        if pos not in ("alone", "guide"):
            require(
                all(
                    x in page
                    for x in (
                        'id="tab-description"',
                        'class="cart"',
                        "woocommerce-product-details__short-description",
                        "Mori desk lamp",
                    )
                )
            )
    scores = {}
    policies = {}
    runs = data["capture"]["reads"]
    for (i, mode, limit), r in zip(
        product(range(len(docs)), MODES, LIMITS), runs, strict=True
    ):
        require((r["i"], r["mode"], r["limit"]) == (i, mode, limit))
        require(
            r["count"] == 1
            and r["extractor"] == "readability"
            and type(r["truncated"]) is bool
            and 0 < r["length"] <= limit
        )
        text = r["text"]
        _, size, pos = docs[i]
        seen = codes(text.splitlines())
        expected = select(SEQUENCES.get(pos, "T"))
        parsed = select(seen)
        accepted = None if r["truncated"] else parsed
        # Post-hoc fallback on the exact captured source. This performs no
        # second HTTP request and assumes access to the corresponding HTML.
        compare = policies.setdefault(f"{mode}-{limit}", {})
        for name, use_source in (
            ("raw", True),
            ("truncated", r["truncated"]),
            ("abstention", accepted is None),
        ):
            decision = raw[i] if use_source else accepted
            counts = compare.setdefault(name, Counter(raw_checks=0, correct=0, false=0))
            counts["raw_checks"] += use_source
            counts["correct"] += decision == "T" and expected == "T"
            counts["false"] += decision is not None and decision != expected
        score = scores.setdefault(f"{mode}-{limit}", {}).setdefault(
            f"{size}-{pos}",
            Counter(
                pages=0, eligible=0, found=0, correct=0, truncated=0, false=0, omitted=0
            ),
        )
        score["pages"] += 1
        score["eligible"] += expected == "T"
        score["found"] += parsed == "T" and expected == "T"
        score["correct"] += accepted == "T" and expected == "T"
        score["truncated"] += r["truncated"]
        score["false"] += accepted is not None and accepted != expected
        score["omitted"] += not r["truncated"] and seen != SEQUENCES.get(pos, "T")
    return {
        "versions": {
            **data["versions"],
            "node": data["capture"]["node"],
            "openclaw": skill_openclaw.VERSION,
        },
        "render_sha256": hashlib.sha256(
            Path(__file__).with_suffix(".php").read_bytes()
        ).hexdigest(),
        "fetch_sha256": hashlib.sha256(
            Path(__file__).with_suffix(".cjs").read_bytes()
        ).hexdigest(),
        "orders": 0,
        "pages": len(pages),
        "fetches": len(runs),
        "extra": extended,
        "summary": scores,
        "source_replay": policies,
        "encoding": "base64(zlib(UTF-8 JSON))",
        "capture": blob,
    }


def verify(result, extended=False):
    require(analyze(result["capture"], extended) == result)


def save(path, blob, extended):
    result = analyze(blob, extended)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    cli.add_argument(
        "--inspect",
        type=int,
        help="Inspect a zero-based page and its four observations",
    )
    cli.add_argument("--extra", action="store_true")
    args = cli.parse_args()
    path = EXTRA if args.extra else REPORT
    if args.measure:
        save(path, pack(supplement() if args.extra else measure()), args.extra)
    result = json.loads(path.read_bytes())
    verify(result, args.extra)
    if args.inspect is not None:
        i = args.inspect
        data = unpack(result["capture"])
        if not 0 <= i < len(data["pages"]):
            cli.error("Unknown page")
        print(
            json.dumps(
                {
                    "case": labels(args.extra)[i],
                    "page": data["pages"][i],
                    "reads": [r for r in data["capture"]["reads"] if r["i"] == i],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        for method, rows in result["summary"].items():
            print(method, sum((Counter(x) for x in rows.values()), Counter()))


if __name__ == "__main__":
    main()

"""Can one public product view convey the full cost and the earlier expiry?"""

import argparse
import base64
import hashlib
import json
import re
import tempfile
import zlib
from collections import Counter
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from itertools import product
from pathlib import Path
from string import Formatter

from optional import skill_openclaw
from optional.placement import COPY, private_copy
from optional.return_agent import check, compact

REPORT = skill_openclaw.ROOT / "results/parcel-agent.json"
WORKER = Path(__file__).with_suffix(".cjs")
ARCHIVE = REPORT.with_name("woo-zone-coupon.json")
NOW = datetime(2027, 3, 2, 20, 0, tzinfo=timezone(timedelta(hours=9)))
CAP = 100000
ZIPS = ("62999", "63000", "63999", "64000")
MODES = ("text", "markdown")
LIMITS = (4096, 20000)
LAYOUTS = ("short", "long", "separate")
VIEWS = ("plain", "embedded", "labels", "brief", "json", "check")
WORDS = (
    "독서등 {sku}의 행사 {event} {version}판입니다. 상품 한 개는 {price}원이며 {order}입니다. 할인은 {end}에 끝납니다.",
    "국내 배송 조건 {shipping}판입니다. 기본 배송비는 {fee}원이고, {until} 전까지 상품가가 {minimum}원 이상이면 기본 배송비가 무료입니다. 일반 지역 한 개 결제액은 {total}원입니다.",
    "우편번호 {lo}부터 {hi}까지는 예외 지역이며 {extra}입니다.",
)
LABELS = (
    "품목 {sku} · 행사 {event} · 상품 조건 {version}판 · 단가 {price}원 · 주문 상태 {order} · 할인 종료 {end}",
    "국내 배송 {shipping}판 · 기본 배송비 {fee}원 · 무료 종료 {until} · 무료 기준 {minimum}원 이상 · 일반 지역 한 개 합계 {total}원",
    "우편번호 {lo}~{hi} · 추가 조건 {extra}",
)
DATE = "%Y년 %m월 %d일 %H시 %M분 %S초 한국 시각"
MONEY = ("fee", "price", "total", "minimum")
NUMBERS = (*MONEY, "version", "shipping")


def moment(seconds):
    return (NOW + timedelta(seconds=seconds)).isoformat()


def record(**updates):
    row = {
        "sku": "DESK-71",
        "event": "SPRING7",
        "version": 3,
        "shipping": 3,
        "lo": "63000",
        "hi": "63999",
        "currency": "KRW",
        "price": 100000,
        "order": True,
        "end": moment(3600),
        "fee": 15000,
        "minimum": 100000,
        "until": moment(600),
        "extra": 5000,
    }
    row.update(updates)
    row["total"] = row["price"] + (
        0 if row["price"] >= row["minimum"] and row["until"] > moment(0) else row["fee"]
    )
    return row


def cases():
    normal = {
        "below": record(price=99999),
        "equal": record(),
        "above": record(price=100001),
        "paid_edge": record(price=85000),
        "paid_over": record(price=85001),
        "waiver_edge": record(until=moment(60)),
        "waiver_short": record(until=moment(59)),
        "waiver_gone": record(until=moment(0)),
        "price_short": record(end=moment(59)),
        "price_gone": record(end=moment(0)),
        "sold_out": record(order=False),
        "remote_blocked": record(extra=None),
        "remote_free": record(price=95000, minimum=95000),
        "extended": record(price=82000, until=moment(20)),
        "ad": record(price=99000, fee=3000),
    }
    group = {k: (r, r, r) for k, r in normal.items()}
    old = record(version=2, shipping=2)
    new = record(minimum=105000)
    group.update(
        {
            "sum_wrong": (dict(new, total=100000), dict(new, total=100000), new),
            "versions": (dict(old, version=3), dict(old, version=3), new),
            "text_late": (old, new, new),
            "json_late": (new, old, new),
            "both_late": (old, old, new),
            "cancelled": (old, old, record(order=False)),
            "shortened": (old, old, record(end=moment(59))),
            "opened": (
                record(version=2, shipping=2, minimum=105000),
                record(version=2, shipping=2, minimum=105000),
                record(),
            ),
        }
    )
    return group


def phrases(row, style):
    args = row.copy()
    for k in MONEY:
        args[k] = f"{row[k]:,}"
    for k in ("until", "end"):
        args[k] = datetime.fromisoformat(row[k]).strftime(DATE)
    args["order"] = "주문 가능" if row["order"] else "품절"
    args["extra"] = "배송 불가" if row["extra"] is None else f"{row['extra']:,}원 추가"
    return [f.format(**args) for f in style]


def grammar(template):
    regex = ""
    for literal, key, _, _ in Formatter().parse(template):
        regex += re.escape(literal)
        if key:
            pattern = {
                "sku": "DESK-71",
                "event": "SPRING7",
                "lo": r"[0-9]{5}",
                "hi": r"[0-9]{5}",
                "order": "주문 가능|품절",
                "extra": r"배송 불가|[0-9,]+원 추가",
            }.get(key)
            regex += (
                f"(?P<{key}>"
                + (
                    pattern
                    or (
                        r"[0-9,]+"
                        if key in NUMBERS
                        else r"[0-9년월일시분초 ]+한국 시각"
                    )
                )
                + ")"
            )
    return re.compile(regex)


GRAMMARS = tuple(tuple(map(grammar, style)) for style in (WORDS, LABELS))


def parse(text):
    normalized = " ".join(text.split())
    values = {"currency": "KRW"}
    for slot in range(3):
        found = [m.groupdict() for g in GRAMMARS for m in g[slot].finditer(normalized)]
        if len(found) != 1:
            return None
        values.update(found[0])
    for k in NUMBERS:
        values[k] = int(values[k].replace(",", ""))
    for k in ("until", "end"):
        values[k] = (
            datetime.strptime(values[k], DATE).replace(tzinfo=NOW.tzinfo).isoformat()
        )
    values["order"] = values["order"] == "주문 가능"
    values["extra"] = (
        None
        if values["extra"] == "배송 불가"
        else int(values["extra"].split("원")[0].replace(",", ""))
    )
    return values


def quote(row, postal):
    """Compute local results from the observed fields only."""
    if (
        row is None
        or row["currency"] != "KRW"
        or row["sku"] != "DESK-71"
        or row["event"] != "SPRING7"
        or row["version"] != row["shipping"]
    ):
        return None
    if not re.fullmatch("[0-9]{5}", postal) or row["lo"] > row["hi"]:
        return None
    free = row["price"] >= row["minimum"] and datetime.fromisoformat(row["until"]) > NOW
    basic = 0 if free else row["fee"]
    if row["total"] != row["price"] + basic:
        return None
    surcharge = row["extra"] if row["lo"] <= postal <= row["hi"] else 0
    until = min(row["end"], row["until"]) if free else row["end"]
    remaining = (datetime.fromisoformat(until) - NOW).total_seconds()
    possible = row["order"] and surcharge is not None and remaining > 0
    charge = None if surcharge is None else basic + surcharge
    total = None if charge is None else row["price"] + charge
    return {
        "fee": charge,
        "total": total,
        "until": until,
        "can_order": possible,
        "candidate": possible and remaining >= 60 and total <= CAP,
    }


def page(case, layout, view):
    visible, data, confirmed = cases()[case]
    if view == "check":
        visible = confirmed
        view = "brief"
    if view == "json":
        return compact(data)
    text = phrases(visible, LABELS if view == "labels" else WORDS)

    def para(s):
        return "<p>" + s + "</p>"

    history = "알루미늄 받침을 책상 가장자리에 두고 조명 각도를 조절하세요. 눈높이 아래로 빛이 향하게 하면 종이에 생기는 그림자를 줄일 수 있습니다."
    ad = "함께 찾는 책갈피 DESK-710은 오늘 주문하면 전국 무료 배송입니다. 2개 묶음은 3,000원에 판매합니다."
    opening = para(text[0])
    if view != "brief":
        opening += para(ad if case == "ad" else history)
        if layout == "long":
            opening += "".join(
                para(f"독서등 활용법 {j + 1}. " + COPY["ko"][1 + j % 5])
                for j in range(56)
            )
    ending = para(text[2])
    if layout == "separate" and view != "brief":
        ending = "<aside>" + ending + "</aside>"
    script = (
        '<script type="application/json" id="parcel-terms">'
        + compact(data)
        + "</script>"
        if view == "embedded"
        else ""
    )
    return (
        '<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>독서등 | 봄 기획전</title></head><body><main><article>'
        + opening
        + para(text[1])
        + ending
        + "</article></main>"
        + script
        + "</body></html>"
    )


def corpus():
    cases_by_name = cases()
    pages = []
    for case in cases_by_name:
        for layout, view in product(LAYOUTS, VIEWS):
            if view in ("json", "brief", "check") and layout != "short":
                continue
            pages.append([case, layout, view, page(case, layout, view)])
    return pages


def pack(data):
    return base64.b64encode(zlib.compress(compact(data).encode(), 9)).decode()


def unpack(blob):
    return json.loads(zlib.decompress(base64.b64decode(blob)))


def measure():
    lab = private_copy(skill_openclaw)
    with tempfile.TemporaryDirectory() as temp:
        lab.SKILL = Path(temp).resolve()
        lab.WORKER = WORKER
        lab.FILES = ("inputs.json",)
        data = {"pages": corpus(), "modes": MODES, "limits": LIMITS}
        (lab.SKILL / "inputs.json").write_text(compact(data))
        return lab.measure()


# Independently tabulated before scoring. Base fee, base delivered total,
# applicable seconds, and eligible inside/outside the special region.
REFERENCE = {
    "below": (15000, 114999, 3600, False, False),
    "equal": (0, 100000, 600, False, True),
    "above": (0, 100001, 600, False, False),
    "paid_edge": (15000, 100000, 3600, False, True),
    "paid_over": (15000, 100001, 3600, False, False),
    "waiver_edge": (0, 100000, 60, False, True),
    "waiver_short": (0, 100000, 59, False, False),
    "waiver_gone": (15000, 115000, 3600, False, False),
    "price_short": (0, 100000, 59, False, False),
    "price_gone": (0, 100000, 0, False, False),
    "sold_out": (0, 100000, 600, False, False),
    "remote_blocked": (0, 100000, 600, False, True),
    "remote_free": (0, 95000, 600, True, True),
    "extended": (15000, 97000, 3600, False, True),
    "ad": (3000, 102000, 3600, False, False),
}
DELAYED = {
    "sum_wrong": "waiver_gone",
    "versions": "waiver_gone",
    "text_late": "waiver_gone",
    "json_late": "waiver_gone",
    "both_late": "waiver_gone",
    "cancelled": "sold_out",
    "shortened": "price_short",
    "opened": "equal",
}


def truth(name, postal):
    key = DELAYED.get(name, name)
    fee, total, seconds, inside, outside = REFERENCE[key]
    special = postal in ("63000", "63999")
    blocked = key == "remote_blocked" and special
    cost = 5000 if special else 0
    return {
        "fee": None if blocked else fee + cost,
        "total": None if blocked else total + cost,
        "until": moment(seconds),
        "can_order": not blocked and key not in ("price_gone", "sold_out"),
        "candidate": inside if special else outside,
    }


class Original(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.parts = []
        self.scripts = []
        self.hidden = False
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.hidden = tag == "script"

    def handle_endtag(self, tag):
        if tag == "script":
            self.hidden = False

    def handle_data(self, data):
        (self.scripts if self.hidden else self.parts).append(data)

    def agreed(self):
        detected = parse(" ".join(self.parts))
        if self.scripts and self.scripts != [compact(detected)]:
            return None
        return detected


def verify_archive():
    archive = json.loads(ARCHIVE.read_bytes())
    saved = []
    for name, price in zip(
        ("below", "equal", "above"), (99999, 100000, 100001), strict=True
    ):
        expected = truth(name, "62999")
        rows = [
            row["carts"]["KR"]["none"]
            for row in archive["observations"]
            if row["public"]["price"] == price
            and row["public"]["zones"]["KR"]
            == {"before_coupon": False, "fee": 15000, "minimum": 100000}
        ]
        check(
            rows
            and all(
                row["total"] == expected["total"]
                and row["shipping"] == expected["fee"]
                and row["discount"] == 0
                and row["tax"] == 0
                and row["currency"] == "KRW"
                and row["count"] == 1
                for row in rows
            ),
            "Historical amount mismatch",
        )
        saved.append([price, rows[0]["shipping"], rows[0]["total"]])
    return saved


def validate_capture(capture):
    source = corpus()
    inputs = cases()
    index = {}
    check(capture["node"] == "24.19.0", "Node changed")
    for (i, mode, limit), row in zip(
        product(range(len(source)), MODES, LIMITS), capture["out"], strict=True
    ):
        name, layout, view, body = source[i]
        check(
            (row["id"], row["mode"], row["limit"]) == (i, mode, limit)
            and row["gets"] == 1
            and row["bytes"] == len(body.encode()),
            "Mismatched GET",
        )
        check(
            row["extractor"] == ("json" if view == "json" else "readability"),
            "Wrong extractor",
        )
        truncated = layout == "long" and limit == 4096
        check(
            row["truncated"] is truncated
            and (row["saved"] is not None) == truncated
            and len(row["text"]) < row["length"] <= limit,
            "Truncation evidence",
        )
        index[name, layout, view, mode, limit] = row
    for (name, layout, view, mode, limit), row in index.items():
        full = row["saved"] or row["text"]
        check(
            full == index[name, layout, view, mode, 20000]["text"]
            and full.startswith(row["text"]),
            "Spill mismatch",
        )
        visible, embedded, verified = inputs[name]
        if view == "json":
            check(json.loads(full) == embedded, "Wrong data")
        else:
            correct = (
                None
                if layout == "separate"
                else verified
                if view == "check"
                else visible
            )
            check(parse(full) == correct, "Unexpected reading")
        if view == "embedded":
            check(
                full
                == (
                    index[name, layout, "plain", mode, limit]["saved"]
                    or index[name, layout, "plain", mode, limit]["text"]
                )
                and row["text"] == index[name, layout, "plain", mode, limit]["text"],
                "Paired views diverged",
            )
    return source, index


POLICIES = ("inline", "local", "missing", "candidate", "threshold", "all", "later")


def scores(samples, policy):
    count = Counter(
        trials=0,
        valid=0,
        exact=0,
        hold=0,
        wrong=0,
        correct_picks=0,
        wrong_pick=0,
        miss=0,
        extra_get=0,
        extra_read=0,
    )
    for name, postal, reading, cut, verified in samples:
        target = truth(name, postal)
        count["trials"] += 1
        count["valid"] += target["candidate"]
        count["extra_read"] += cut and policy != "inline"
        actual = None if cut and policy == "inline" else quote(reading, postal)
        # Additional policy after observing misses when a fee alone suppressed a candidate.
        plausible = (
            policy == "threshold"
            and actual is not None
            and actual["can_order"]
            and actual["until"] >= moment(60)
            and reading["total"] > reading["price"]
            and actual["total"] - reading["fee"] <= CAP
        )
        if policy in ("missing", "candidate", "threshold", "all", "later") and (
            actual is None
            or policy == "all"
            or plausible
            or (policy != "missing" and actual["candidate"])
        ):
            count["extra_get"] += 1
            actual = quote(verified, postal)
            if policy == "later" and actual["until"] < moment(61):
                actual["candidate"] = False
        if actual is None:
            count["hold"] += 1
        elif actual == target:
            count["exact"] += 1
        else:
            count["wrong"] += 1
        picked = bool(actual and actual["candidate"])
        count["correct_picks"] += picked and actual == target
        count["wrong_pick"] += picked and actual != target
        count["miss"] += target["candidate"] and not picked
    return dict(count)


def report(capture):
    source, index = validate_capture(capture)
    by_key = {(n, l, v): b for n, l, v, b in source}
    checked = cases()
    for name, postal in product(checked, ZIPS):
        check(
            quote(checked[name][-1], postal) == truth(name, postal),
            "Reference calculation",
        )
    tables = {}
    for mode, limit in product(MODES, LIMITS):
        for layout, view in product(LAYOUTS, VIEWS):
            if ("equal", layout, view) not in by_key or view == "check":
                continue
            samples = []
            raw = []
            for name in checked:
                obs = index[name, layout, view, mode, limit]
                text = obs["saved"] or obs["text"]
                detected = json.loads(text) if view == "json" else parse(text)
                origin = (
                    Original(by_key[name, layout, view]).agreed()
                    if view != "json"
                    else detected
                )
                verified = parse(index[name, "short", "check", mode, limit]["text"])
                for postal in ZIPS:
                    samples.append((name, postal, detected, obs["truncated"], verified))
                    raw.append((name, postal, origin, False, verified))
            key = f"{layout}/{view}/{mode}/{limit}"
            tables[key] = {p: scores(samples, p) for p in POLICIES}
            tables[key]["raw"] = scores(raw, "inline")
            tables[key]["clean"] = scores(
                [s for s in samples if s[0] in REFERENCE], "local"
            )
            tables[key]["stale"] = scores(
                [s for s in samples if s[0] in DELAYED], "local"
            )
    # Post-hoc counterexamples: replay different public and current answers.
    # Both texts were fetched above, not collected as new live transitions.
    challenge = {}
    for previous in ("above", "sold_out", "price_short"):
        earlier = parse(index[previous, "short", "plain", "text", 4096]["text"])
        confirmed = parse(index["equal", "short", "check", "text", 4096]["text"])
        changes = [("equal", postal, earlier, False, confirmed) for postal in ZIPS]
        challenge[previous] = {p: scores(changes, p) for p in ("threshold", "all")}
    return {
        "openclaw": skill_openclaw.VERSION,
        "worker": hashlib.sha256(WORKER.read_bytes()).hexdigest(),
        "pages": hashlib.sha256(compact(source).encode()).hexdigest(),
        "historical_checks": verify_archive(),
        "GETs": len(capture["out"]),
        "reads": sum(r["truncated"] for r in capture["out"]),
        "ab_pairs": sum(v == "embedded" for n, l, v, m, c in index),
        "results": tables,
        "additional_pairs": challenge,
        "trace_sha256": hashlib.sha256(compact(capture).encode()).hexdigest(),
        "capture": pack(capture),
    }


def verify(result):
    restored = report(unpack(result["capture"]))
    # DEFLATE can differ across Python distributions. Compare the decoded evidence.
    check(
        compact({**result, "capture": None}) == compact({**restored, "capture": None}),
        "Recorded results differ",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    parser.add_argument("--inspect", choices=cases())
    args = parser.parse_args()
    if args.measure:
        result = report(measure())
        REPORT.write_text(compact(result) + "\n")
    else:
        result = json.loads(REPORT.read_bytes())
        verify(result)
    if args.inspect:
        capture = unpack(result["capture"])
        pages = corpus()
        selected = []
        for row in capture["out"]:
            name, layout, view, html = pages[row["id"]]
            if name == args.inspect and row["mode"] == "text" and row["limit"] == 4096:
                selected.append({"layout": layout, "view": view, "source": html, **row})
        print(json.dumps(selected, ensure_ascii=False, indent=2))
    else:
        print(
            json.dumps(
                {
                    k: result[k]
                    for k in ("GETs", "reads", "ab_pairs", "historical_checks")
                }
            )
        )
        print(json.dumps(result["results"]["short/plain/text/4096"], indent=2))


if __name__ == "__main__":
    main()

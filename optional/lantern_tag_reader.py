"""Offline BlogWatcher 0.0.4 scanner replay with local Tag shipping estimates."""

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/lantern-tag-reader.json"
PLAN = ROOT / "research/lantern-tag-reader-plan.ko.md"
FOLLOW = ROOT / "research/lantern-tag-reader-follow-plan.ko.md"
GO = ROOT / "optional/lantern_tag_reader.go"
PLUGIN = ROOT / "woocommerce/offerwatch-tag/offerwatch-tag.php"
CACHE = ROOT / "artifacts/tag-reader"
MIRROR = ROOT / "artifacts/feed-tools/gopath/pkg/mod/cache/download"
MODULE = MIRROR / "github.com/!hyaxia/blogwatcher/@v/v0.0.4.zip"
SOURCE_PIN = "9b3efe8fbed4179ffd261d82cb841bb4071ef56b830deb1042c003470f6a8e63"
PIN = "b6d5c62533e2e2ed8fb2b080e7bbdec1cfa9e0e02eceb7dd9a96f1dc2afb8c46"


def require(ok):
    if not ok:
        raise ValueError("Inconsistent Tag reader observation")


def encode(obj):
    return (
        json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        + "\n"
    ).encode()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compile_reader(work):
    require(digest(MODULE) == SOURCE_PIN)
    with zipfile.ZipFile(MODULE) as src:
        src.extractall(work)
    folder = work / "github.com/Hyaxia/blogwatcher@v0.0.4"
    (folder / "observe.go").write_bytes(GO.read_bytes())
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(work),
        "TMPDIR": str(work),
        "GOPATH": str(CACHE / "go"),
        "GOPROXY": MIRROR.as_uri(),
        "GOENV": "off",
        "GOSUMDB": "off",
        "GOTOOLCHAIN": "local",
        "GOWORK": "off",
        "GOCACHE": str(CACHE / "compiled"),
        "CGO_ENABLED": "0",
    }
    binary = work / "read"
    subprocess.run(
        ["go", "build", "-mod=readonly", "-buildvcs=false", "-o", binary, "observe.go"],
        cwd=folder,
        env=env,
        check=True,
        timeout=240,
    )
    return binary


FEES = (3000, 3000, 0, 0, 2500, 3000, 0, 3000, 3000, 9000, 0)
ALL = tuple(range(len(FEES)))
SKIPS = (0, 1, 5, 8, 10)
SITE = "https://shop.invalid"
PAGE = "/product/LOC01"
LIMIT = {"direct_one": 1, "direct_two": 2, "direct_three": 3}
MODES = (
    "span",
    "fixed",
    "amount",
    "revision",
    "render",
    "site_feed",
    "history",
    "direct",
    "span_skip",
    "revision_skip",
    "history_skip",
    "direct_one_skip",
    "direct_two_skip",
    "direct_three_skip",
)
TRANSITIONS = tuple(i for i in ALL if i == 0 or FEES[i] != FEES[i - 1])
HTML_LABEL = "국내 일반 배송 · 비회원 한 개 기준 · "
PHP = r"""
define("ABSPATH", __DIR__);
function add_filter(...$args) {}
function esc_html($s) {return htmlspecialchars($s, ENT_QUOTES, "UTF-8");}
function esc_attr($s) {return esc_html($s);}
require $argv[1];
foreach(json_decode(stream_get_contents(STDIN),true) as $q) {
  echo json_encode(\OfferWatch\Tag\note($q), JSON_THROW_ON_ERROR)."\n";
}
"""


def source_hash():
    php = PLUGIN.read_bytes().split(b"\nfunction note(", 1)[1].split(b"\n}", 1)[0]
    return {
        "go_sha256": digest(GO),
        "plan_sha256": digest(PLAN),
        "follow_sha256": digest(FOLLOW),
        "blogwatcher_zip_sha256": SOURCE_PIN,
        "note_sha256": hashlib.sha256(php).hexdigest(),
    }


def value(n):
    return f"{n:,}원" if n else "무료"


def notes(run):
    qs = [
        {"sku": "LOC01", "shipping": fee, "unit": 97500, "threshold": None}
        for fee in sorted(set(FEES))
    ]
    qs.append({"sku": "LOC01", "shipping": 0, "unit": 100000, "threshold": 100000})
    qs.append({"sku": "LOC01", "shipping": 0, "unit": 97500, "threshold": 80000})
    expected = [
        f'<p class="ow-delivery">{HTML_LABEL}'
        + (f"{q['threshold']:,}원 이상 주문 시 " if q["threshold"] else "")
        + f'<span class="ow-shipping" data-krw="{q["shipping"]}" data-sku="LOC01">{value(q["shipping"])}</span></p>'
        for q in qs
    ]
    if run:
        runtime = ROOT / "artifacts/woo/runtime/usr"
        data = subprocess.run(
            [runtime / "bin/php8.5", "-n", "-r", PHP, PLUGIN],
            input=encode(qs),
            env={"LD_LIBRARY_PATH": str(runtime / "lib/x86_64-linux-gnu")},
            capture_output=True,
            check=True,
            timeout=10,
        )
        actual = [json.loads(line) for line in data.stdout.splitlines()]
        require(expected == actual and not data.stderr)
        expected = actual
    return dict(
        zip([*sorted(set(FEES)), "threshold", "low_threshold"], expected, strict=True)
    )


def notice(t):
    return f"/delivery/LOC01/r{t}"


def target(mode, i):
    revision = max(t for t in TRANSITIONS if t <= i)
    if mode == "fixed":
        return "/delivery/LOC01"
    if mode == "amount":
        return "/delivery/LOC01/fee" + str(FEES[i])
    if mode == "render":
        return "/delivery/LOC01/page" + str(i)
    return notice(revision)


def article(t):
    return f"LOC01 배송비 {value(FEES[t])}"


def page(note, unit=97500, feed=False):
    link = (
        '<link rel="alternate" type="application/rss+xml" href="/feed">' if feed else ""
    )
    return (
        '<!doctype html><html lang="ko"><head><meta charset="utf-8">'
        + link
        + '</head><body><h1>LOC01</h1><p>상품가 <span class="ow-unit" data-krw="'
        + str(unit)
        + '">'
        + value(unit)
        + "</span></p>"
        + note
        + "</body></html>"
    )


def rss(items):
    return (
        '<rss version="2.0"><channel><title>매장</title><link>'
        + SITE
        + "</link><description>업데이트</description>"
        + "".join(
            f"<item><title>{title}</title><link>{SITE + url}</link></item>"
            for url, title in items
        )
        + "</channel></rss>"
    )


def fixture(mode, i, cards):
    note = cards[FEES[i]]
    if mode not in ("span", "history") and not mode.startswith("direct"):
        visible = value(FEES[i])
        note = note.replace(
            ">" + visible + "</span>",
            f'><a href="{target(mode, i)}">{visible}</a></span>',
        )
    feed = delivery = ""
    items = [(notice(t), article(t)) for t in reversed(TRANSITIONS) if t <= i]
    if mode == "site_feed" or mode.startswith("direct"):
        feed = rss([("/news", "매장 소식")])
    if mode == "history":
        feed = rss(items)
    if mode.startswith("direct"):
        delivery = rss(items[: LIMIT.get(mode)])
    return {"Page": page(note, feed=bool(feed)), "Feed": feed, "Delivery": delivery}


def cases(cards):
    a, b = cards[3000], cards[0]
    return {
        "paid": page(a),
        "free": page(b),
        "qualified": page(cards["threshold"], 100000),
        "above_minimum": page(cards["low_threshold"]),
        "bad_threshold": page(cards["low_threshold"].replace("80,000", "8,0000")),
        "double_unit": page(
            cards["low_threshold"]
            + '<span class="ow-unit" data-krw="99999">99,999원</span>'
        ),
        "under_minimum": page(cards["threshold"]),
        "wrong_item": page(a.replace("LOC01", "LOC02")),
        "other_first": page(a.replace("LOC01", "LOC02") + b),
        "missing": page(""),
        "same_twice": page(a + a),
        "conflict": page(b + a),
        "attr_missing": page(a.replace('data-krw="3000"', "")),
        "display_free": page(a.replace("3,000원", "무료")),
        "attr_free": page(a.replace('"3000"', '"0"')),
        "bad_amount": page(a.replace('"3000"', '"3,000"')),
        "leading_zero": page(a.replace('"3000"', '"03000"')),
        "negative": page(a.replace('"3000"', '"-3000"')),
        "hidden": page("<div hidden>" + a + "</div>"),
        "member": page(b.replace("비회원", "회원")),
        "pickup": page(b.replace("국내 일반 배송", "매장 픽업")),
        "stale": page(b),
        "css_hidden": page("<style>.ow-shipping{display:none}</style>" + b),
        "outside": page(b.replace('class="ow-delivery"', 'class="related"')),
    }


def data(render=False):
    cards = notes(render)
    jobs = {
        k: [
            fixture(k.removesuffix("_skip"), i, cards)
            for i in (SKIPS if k.endswith("_skip") else ALL)
        ]
        for k in MODES
    }
    return {"Runs": jobs, "Controls": cases(cards)}


def measure():
    CACHE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=CACHE) as d:
        work = Path(d)
        binary = compile_reader(work)
        result = subprocess.run(
            [binary],
            cwd=work,
            input=encode(data(True)),
            env={"HOME": d, "TMPDIR": d},
            capture_output=True,
            check=True,
            timeout=60,
        )
        require(not result.stderr)
        return json.loads(result.stdout)


PROBES = [
    PAGE,
    "/feed",
    "/feed/",
    "/rss",
    "/rss/",
    "/feed.xml",
    "/rss.xml",
    "/atom.xml",
    "/index.xml",
    PAGE,
]


def check_run(name, rows, samples):
    times = SKIPS if name.endswith("_skip") else ALL
    mode = name.removesuffix("_skip")
    db = {}
    requests = body = reported = bogus = older = 0
    seen = set()
    eligible = {i for i in ALL[1:] if 97500 + FEES[i] <= 100000 < 97500 + FEES[i - 1]}
    prior = None
    changed = 0
    for i, row, sample in zip(times, rows, samples, strict=True):
        fee = FEES[i]
        newest = max(x for x in TRANSITIONS if x <= i)
        available = {}
        if mode.startswith("direct") or mode == "history":
            revisions = [k for k in TRANSITIONS if k <= i]
            available = {
                SITE + notice(k): (article(k), k)
                for k in revisions[-LIMIT.get(mode, len(revisions)) :]
            }
        elif mode == "site_feed":
            available = {SITE + "/news": ("매장 소식", None)}
        elif mode != "span":
            available = {SITE + target(mode, i): (value(fee), newest)}
        if mode.startswith("direct"):
            paths = ["/delivery.xml"]
        elif mode in ("history", "site_feed"):
            paths = ([PAGE] if i == 0 else []) + ["/feed"]
        else:
            paths = PROBES
        lookup = {PAGE: "Page", "/feed": "Feed", "/delivery.xml": "Delivery"}
        size = sum(len(sample[lookup[p]].encode()) for p in paths if p in lookup)
        additions = 0
        for url, (text, x) in available.items():
            if url in db:
                continue
            db[url] = text
            additions += 1
            if i and x is not None:
                reported += 1
                if x == 0 or x in seen:
                    bogus += 1
                elif x != newest:
                    older += 1
                if x:
                    seen.add(x)
        # The goquery companion consumes the page directly, independent of the scanner.
        expected = (
            str(fee)
            if mode in ("span", "history") or mode.startswith("direct")
            else "hold"
        )
        require(
            encode(row)
            == encode(
                {
                    "Amount": expected,
                    "Source": "scraper" if paths == PROBES else "rss",
                    "Requests": paths,
                    "Found": len(available),
                    "Bytes": size,
                    "Added": additions,
                    "Stored": sorted(db.items()),
                }
            )
        )
        if prior is not None and row["Amount"] != prior:
            changed += 1
        prior = row["Amount"]
        requests += len(paths)
        body += size
    return {
        "reads": len(times),
        "requests": requests,
        "response_body": body,
        "initial_articles": rows[0]["Added"],
        "new_after_registration": reported,
        "changed_revisions": sorted(seen),
        "missed": sorted(set(TRANSITIONS[1:]) - seen),
        "extra": bogus,
        "already_replaced": older,
        "qualifying_changes": sorted(eligible & seen),
        "observed_fee_changes": changed if mode == "span" else None,
    }


def package(result):
    expected = data()
    require(set(result) == {"controls", "runs"} and set(result["runs"]) == set(MODES))
    controls = dict.fromkeys(expected["Controls"], "hold")
    controls.update(
        paid="3000",
        free="0",
        qualified="0",
        above_minimum="0",
        other_first="0",
        stale="0",
        css_hidden="0",
    )
    require(result["controls"] == controls)
    scores = {
        name: check_run(name, result["runs"][name], expected["Runs"][name])
        for name in MODES
    }
    return {
        "evidence": result,
        "scores": scores,
        "sources": source_hash(),
        "monitor": "BlogWatcher v0.0.4",
        "fixtures_sha256": hashlib.sha256(encode(expected)).hexdigest(),
        "fees": list(FEES),
        "sparse_indices": list(SKIPS),
        "unit": 97500,
    }


def verify():
    require(digest(OUT) == PIN)
    doc = json.loads(OUT.read_bytes())
    require(OUT.read_bytes() == encode(package(doc["evidence"])))
    return doc


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--replay", action="store_true")
    args = p.parse_args()
    doc = verify()
    if args.replay:
        require(encode(package(measure())) == encode(doc))
    for name in MODES:
        s = doc["scores"][name]
        print(
            name,
            f"revisions={len(s['changed_revisions'])}/{len(TRANSITIONS) - 1} extra={s['extra']} older={s['already_replaced']} requests={s['requests']} body={s['response_body']}",
        )

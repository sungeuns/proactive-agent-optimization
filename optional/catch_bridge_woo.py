"""One public WooCommerce batch, two watched products and one basket slot."""

import argparse
import gzip
import json
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import catch_detour_shop as fixture
from .lantern_latch_pulse_http import ROOT, digest, need

PHP = Path(__file__).with_suffix(".php")
FILE = ROOT / "results/measured/catch-bridge-woo.json"
PLAN = ROOT / "research/catch-bridge-woo-plan.ko.md"
shop = fixture.shop
SKUS = ("SKU0000", "SKU0001")
BODY = PHP.read_bytes()
ORDINARY = (95000, -120, 600, True, "E1")
REGULAR = (120000, -120, 600, True, "E1")
FRESH = (*ORDINARY[:-1], "E2")


def worker():
    raw = fixture.replace(
        fixture.WORKER,
        b"'export', 'quote', 'products'",
        b"'write', 'native','extended','pages','quote','peer'",
    )
    raw = fixture.replace(
        raw,
        b"if ($op === 'export') {",
        rb"""if (!in_array($op,['quote','peer'],true)) {
                require $lab.'/bridge.php';
                $data = ow_b_run($op);
                if (ob_get_clean() !== '') throw new RuntimeException();
                fwrite(STDOUT,json_encode($data,JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR)."\n");
            } elseif ($op === 'export') {""",
    )
    return fixture.replace(
        raw,
        b"""if ($op === 'quote') {
                    $args = ['quote','SKU0000'];""",
        b"""if (in_array($op,['quote','peer'],true)) {
                    $args = ['quote',$op==='quote'?'SKU0000':'SKU0001'];""",
    )


class Shop(shop.Shop):
    def __init__(self, site, stack):
        self.lab = site.root
        with (site.root / "bridge.php").open("xb") as f:
            f.write(BODY)
        super().__init__(site, stack)
        self.anchor = int(time.time())

    def write(self, rows, fee=4000):
        (self.lab / "bridge-local.json").write_text(
            json.dumps([self.anchor, fee, rows])
        )
        need(
            self._call("write")
            == [
                [sku, str(row[0]), row[0] < 120000]
                for sku, row in zip(SKUS, rows, strict=True)
                if row
            ]
        )

    def read(self):
        jobs = [
            self.jobs.submit(self._call, n)
            for n in ("native", "extended", "pages", "quote", "peer")
        ]
        return [j.result() for j in jobs]


@contextmanager
def store():
    with TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
        path = Path(tmp) / "bridge-worker.php"
        path.write_bytes(worker())
        with (
            patch.object(shop, "PHP", path),
            patch.object(shop, "Shop", Shop),
            patch.object(shop, "COUNT", 4),
            shop.store() as s,
        ):
            yield s


# Every pair is also repeated with roles exchanged. In all but the final
# fault injections the proposed field carries the seller's true intent.
# Tuple: new product, old product, hidden delisting on new, hidden on old.
CASES = {
    "steady": (FRESH, ORDINARY, True, False),
    "extend": (FRESH, (95000, -120, 900, True, "E1"), True, False),
    "shorten": (FRESH, (95000, -120, 360, True, "E1"), True, False),
    "correction": (FRESH, (95000, -60, 600, True, "E1"), True, False),
    "reprice": (FRESH, (96000, -120, 600, True, "E1"), True, False),
    "pause": (FRESH, ORDINARY, True, True),
    "no_break": (FRESH, ORDINARY, False, False),
    "shifted": ((95000, -60, 600, True, "E2"), ORDINARY, True, True),
    "new_price": ((96000, -120, 600, True, "E2"), ORDINARY, True, True),
    "stock": ((95000, -120, 600, False, "E2"), ORDINARY, True, False),
    "shipping": (FRESH, ORDINARY, True, False),
    "stopped": ((*REGULAR[:-1], "E2"), ORDINARY, True, False),
    "withdrawn": (FRESH, ORDINARY, True, False),
    "stale_id": (ORDINARY, ORDINARY, True, True),
    "missing_id": ((*FRESH[:-1], ""), ORDINARY, True, True),
    "wrong_id": (FRESH, FRESH, True, True),
}
FAULTS = {"stale_id", "missing_id", "wrong_id"}
MODES = ("always", "html", "batch", "start", "terms", "automatic", "episode")
BASE = [ORDINARY, ORDINARY]


def case(name, flip):
    first, second, off, other = CASES[name]
    swapped = [first, second][:: (-1 if flip else 1)]
    gap = [
        REGULAR if flag else None for flag in ([other, off] if flip else [off, other])
    ]
    return swapped, gap, (7000 if name == "shipping" else 4000)


def encode(value):
    return json.dumps(
        value, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode()


def exact(first, second):
    need(encode(first) == encode(second))


def sources():
    return {
        "plan": digest(PLAN.read_bytes()),
        "python": digest(Path(__file__).read_bytes()),
        "fixture": digest(Path(shop.__file__).read_bytes()),
        "worker": digest(worker()),
        "php": digest(BODY),
        "quote": digest(shop.scripts()["quote"]),
        "seed": digest(Path(shop.prior.__file__).read_bytes()),
    }


def collect(s):
    a, b, p, c, d = s.read()
    raw = [v["body"].encode() for v in (a, b)]
    native, extended = [json.loads(x) for x in raw]
    need(len(native) == len(extended) == len(p) == 2)
    out = []
    for sku, n, e, (html, ld, phase), cart in zip(
        SKUS, native, extended, p, [c, d], strict=True
    ):
        need(sku == ld["sku"] == n["sku"] == cart["sku"])
        need(n["extensions"] == {} and list(e["extensions"]) == ["ow-trial"])
        addon = e["extensions"].pop("ow-trial")
        exact(n, e)
        need(
            not set(n).intersection(
                {
                    "validFrom",
                    "validThrough",
                    "episode",
                    "date_on_sale_to",
                    "date_on_sale_from",
                }
            )
        )
        (offer,) = ld["offers"]
        need(offer["@type"] == "Offer" and offer["priceCurrency"] == "KRW")
        need(
            n["prices"]["currency_code"] == "KRW"
            and n["prices"]["currency_minor_unit"] == 0
        )
        out.append(
            {
                "html": html,
                "batch": [n["on_sale"], n["is_in_stock"], int(n["prices"]["price"])],
                "ld": [
                    int(offer["price"]),
                    offer.get("validFrom"),
                    offer.get("validThrough"),
                    offer["priceValidUntil"],
                    offer["availability"].split("/")[-1],
                ],
                "ld_hash": digest(encode(ld)),
                "auto": phase,
                "field": addon,
                "cart": cart,
            }
        )
    return {
        "items": out,
        "at": b["at"],
        "bytes": [len(body) for body in raw],
        "gzip": [len(gzip.compress(body, compresslevel=6, mtime=0)) for body in raw],
        "hash": [digest(body) for body in raw],
    }


def measure():
    with store() as s:
        trials = []
        for name in CASES:
            for flip in (0, 1):
                target, gap, fee = case(name, flip)
                s.write(BASE)
                old = collect(s)
                if any(gap):
                    s.write(gap)
                s.write(target, fee)
                current = collect(s)
                trials.append([name, flip, old, current])
    return {
        "sources": sources(),
        "versions": s.versions,
        "anchor": s.anchor,
        "before": s.before,
        "after": s.after,
        "trials": trials,
    }


def export(data):
    records = []
    for sku, item in zip(SKUS, data["items"], strict=True):
        sale, stock, price = item["batch"]
        e = item["field"]
        need(sale and stock and e["episode"] and e["start"] <= data["at"] < e["end"])
        records.append(dict(sku=sku, **e, price=price, active=True))
    return {
        "version": 1,
        "store": "woo1",
        "channel": "web",
        "currency": "KRW",
        "at": data["at"],
        "offers": records,
    }


def html_price(text):
    import re

    match = re.fullmatch(r'<p class="price">(.+)</p>\n?', text)
    need(match)
    body = match[1]
    if "<ins " in body:
        parts = re.findall(r"<bdi>([\d,]+)<span ", body)
        need(len(parts) == 2 and parts[0] == "120,000")
        return True, int(parts[1].replace(",", ""))
    need("120,000" in body)
    return False, 120000


def check_read(data, expected, fee, t):
    from datetime import datetime, timedelta, timezone

    zone = timezone(timedelta(hours=9))

    def stamp(offset):
        return datetime.fromtimestamp(t + offset, zone).isoformat()

    need(all(len(data[key]) == 2 for key in ["items", "bytes", "gzip", "hash"]))
    need(all(len(bytes.fromhex(v)) == 32 for v in data["hash"]))
    need(
        all(
            500 < g < n < 10000
            for g, n in zip(data["gzip"], data["bytes"], strict=True)
        )
    )
    need(t <= data["at"] < t + 300)
    for sku, item, (price, start, end, stock, episode) in zip(
        SKUS, data["items"], expected, strict=True
    ):
        sale = price < 120000
        exact(item["batch"], [sale, stock, price])
        exact(html_price(item["html"]), [sale, price])
        need(len(bytes.fromhex(item["ld_hash"])) == 32)
        from_at, until_at = (stamp(start), stamp(end)) if sale else (None, None)
        exact(item["ld"][:3], [price, from_at, until_at])
        if sale:
            need(item["ld"][3] == until_at[:10])
        need(item["ld"][4] == ("InStock" if stock else "OutOfStock"))
        exact(
            item["field"],
            {
                "episode": episode,
                "start": t + start if sale else 0,
                "end": t + end if sale else 0,
            },
        )
        live, count = item["auto"]
        need(live is sale and type(count) is int and count > 0)
        cart = item["cart"]
        at, done = cart["at"], cart["end"]
        need(t * 1000 <= at <= done < (t + 300) * 1000)
        exact(
            cart,
            {
                "at": at,
                "end": done,
                "sku": sku,
                "stock": stock,
                "unit": price,
                "fee": fee if stock else None,
                "total": price + fee if stock else None,
                "quantity": int(stock),
                "currency": "KRW",
                "until": (t + end) * 1000 if sale else 0,
            },
        )


def offer(mode, before, now):
    if mode == "html":
        sale, amount = html_price(now["html"])
        return sale and amount != html_price(before["html"])[1]
    if mode in ("start", "terms"):
        ld = now["ld"]
        return (
            ld[1] is not None
            and ld[4] == "InStock"
            and (
                ld[1] != before["ld"][1]
                if mode == "start"
                else ld[:3] != before["ld"][:3]
            )
        )
    live, stock, amount = now["batch"]
    if not live or not stock:
        return False
    if mode == "batch":
        return amount != before["batch"][2]
    if mode == "always":
        return True
    if mode == "automatic":
        return now["auto"][1] > before["auto"][1]
    need(mode == "episode")
    token = now["field"]["episode"]
    return bool(token) and token != before["field"]["episode"]


def tally(rows, mode, limit):
    items = {"known": 0, "slots": 0, "hits": 0, "old": 0, "hold": 0}
    for name, flip, a, b in rows:
        if name == "withdrawn":
            continue

        def valid(i, b=b):
            live, stock, _ = b["items"][i]["batch"]
            total = b["items"][i]["cart"]["total"]
            return live and stock and total is not None and total <= 100000

        items["known"] += valid(flip)
        choices = [i for i in range(2) if offer(mode, a["items"][i], b["items"][i])][
            :limit
        ]
        for i in choices:
            items["slots"] += 1
            code = "hold" if not valid(i) else "hits" if i == flip else "old"
            items[code] += 1
    return items


def analyze(report):
    exact(report["sources"], sources())
    exact(report["before"], report["after"])
    need(report["after"]["orders"] == 0)
    need(report["versions"]["timezone"] == "Asia/Seoul")
    rows = report["trials"]
    need([(n, f) for n, f, _, _ in rows] == [(n, f) for n in CASES for f in (0, 1)])
    plain = [0, 0]
    compressed = [0, 0]
    same = {"html": 0, "batch": 0, "ld": 0, "extended": 0}
    last_end = 0
    transitions = None
    for name, flip, a, b in rows:
        target, gap, fee = case(name, flip)
        check_read(a, BASE, 4000, report["anchor"])
        check_read(b, target, fee, report["anchor"])
        for packet in (a, b):
            need(last_end <= min(i["cart"]["at"] for i in packet["items"]))
            last_end = max(i["cart"]["end"] for i in packet["items"])
            for i in range(2):
                plain[i] += packet["bytes"][i]
                compressed[i] += packet["gzip"][i]
        current = [x["auto"] for x in a["items"]]
        if transitions is not None:
            exact(current, [[True, n + int(not live)] for live, n in transitions])
        transitions = [x["auto"] for x in b["items"]]
        exact(
            transitions,
            [
                [
                    amount < 120000,
                    current[i][1] + int(gap[i] is not None and amount < 120000),
                ]
                for i, (amount, *_) in enumerate(target)
            ],
        )
        same["batch"] += int(a["hash"][0] == b["hash"][0])
        same["extended"] += int(a["hash"][1] == b["hash"][1])
        for k, field in [("html", "html"), ("ld", "ld_hash")]:
            same[k] += int(
                [item[field] for item in a["items"]]
                == [item[field] for item in b["items"]]
            )
        if name == "pause":
            need(a["hash"][0] == b["hash"][0] and a["hash"][1] != b["hash"][1])
            for key in ["html", "ld_hash", "batch"]:
                exact([i[key] for i in a["items"]], [i[key] for i in b["items"]])
    clean = [r for r in rows if r[0] not in FAULTS]
    stress = [r for r in rows if r[0] in FAULTS]

    def scores(data):
        return {str(k): {m: tally(data, m, k) for m in MODES} for k in (1, 2)}

    return {
        "bytes": plain,
        "gzip": compressed,
        "same": same,
        "main": scores(clean),
        "stress": scores(stress),
    }


def verify(report):
    summary = analyze(report)
    exact(summary, report["summary"])
    return summary


def main():
    arg = argparse.ArgumentParser()
    group = arg.add_mutually_exclusive_group()
    for key in ("measure", "replay", "example"):
        group.add_argument("--" + key, action="store_true")
    opts = arg.parse_args()
    if opts.measure or opts.replay:
        report = measure()
        report["summary"] = analyze(report)
        if opts.measure:
            FILE.write_bytes(encode(report) + b"\n")
        else:
            earlier = json.loads(FILE.read_bytes())
            saved = verify(earlier)
            for name in ("main", "stress", "same"):
                exact(report["summary"][name], saved[name])
            exact(earlier["versions"], report["versions"])
    else:
        report = json.loads(FILE.read_bytes())
    summary = verify(report)
    if opts.example:
        probe = next(b for k, f, _, b in report["trials"] if k == "pause" and not f)
        print(json.dumps(export(probe)))
    else:
        print(json.dumps(summary))


if __name__ == "__main__":
    main()

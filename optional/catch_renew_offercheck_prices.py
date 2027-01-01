"""Compact price and literal grammar traces. Never persist product names or prose."""

import gzip
import io
import json
import re
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import date

from tools import offerwatch_renew_offercheck as tool

from .catch_renew_dailywatch_prices import ROOT, SOURCE, digest, encode, need, price

URL = "https://data.gov.hk/en-data/dataset/cc-pricewatch-pricewatch/resource/7ff6210f-f04a-4d12-81a5-ba20aac5558a"
DATA = ROOT / "artifacts/ow-offercheck/hk"
FILE = ROOT / "results/measured/catch-renew-offercheck-prices.json.gz"
PIN = "3fb03af75ceb1fc7178bac4fefa97e0bc299bd7b94cba271ec238d1dccd9b5b8"
PINS = {
    "202409": "a0ab93bbad069c57ffc2f3250b1d59cca76ad05e91b56744a874b349ba956452",
    "202412": "923bf2f066d39a6a1affd5326fceb101b2734ed10d8a3b6d416eadcb5c3597a6",
    "202512": "3c414748236fa0d678f31f556e1759a20507ff9a3a397730d690d3cedbc67d6d",
    "202612": "29a3a075b23dacfde8829f806f8c44c665f1a69b016c91828a0d9ffed53d3ae1",
    "20261202": "16fcddda638bdaf0443f59558b5cc4214a68be04cd741858eb9d5676f8475541",
    "20261203": "f28e910d7c1ef819fe7ef23aa55b54abd16cce6311135dd2ca578f3a1b892a12",
    "20261204": "1b396719c3307ebad0bba58f43d5fc6ddca1d92b7dda81da578b31b6dcd69863",
    "20261205": "812133337f7a140f6b05123ad3fb2f1e312de408c5988ae545709e5bcd58b34f",
    "20261206": "2e0f7f5794dd98afeefedb36579df16834756b12629203b37cbca1b2545e50ed",
    "20261207": "5020d59ad1a6822c68547a86d4380da18eb73ea8ec0106cd5291bed0b049efcb",
    "20261208": "c4a7d115c44e116d935f71c62ce1df38f8a99b3514a36e2016a4bdfe59fb53c0",
    "20261209": "921d45ecb028435da0633e28ed09ca2eebe4571828261db4eb53d8163f07e350",
    "20261210": "ea7408321b03a080fc4facee757dda98de68a53da9f75fe809d2a0a51001954c",
    "20261211": "0d824b76eda25e9848d725809674607fe88c959958fb3245a0dc7ee4b35a5b94",
    "20261212": "bc161833a09f6bf41db036e162546417c0e15cefe0731b02a9e1d28b5d359de7",
    "20261213": "c42aaefcf77a9613493d3117d276857115daf009da550b569cc90ef3019ba93f",
    "20261214": "5e07e4ad470802a3f98d6a87ae3663fec55e864768aa38531320fc37bf34bc47",
    "20261215": "c148bc7d1bb8c4bc8a3d79785ac179ffc956287a3738dd867b2a6c7eba4b572d",
    "20261216": "400d641d10006457756503c55f7b534a54d049d21d20e54fbe60a89bfd3e17ea",
    "20261217": "6dcfc60086d97ce6f020790ab2bc4fb686b018e7a1e0f956f47051af7754f043",
    "20261218": "3a9d6ce00bcca99ccc8c6ac26e1f069b876ffe8df3f114d4e84b3add62ef1b53",
    "20261219": "4062b8567a72ca0c883ee43596090ce3efdba872aa7b14ce69ae5a37e573a123",
    "20261220": "0760012158d8b9333037d70d35f699728bc91b18588cbb09cdef9d9503c4b190",
    "20261221": "b3bcc18b09b4ea1269697a4545df9102d452e218749782c3cbb978939dfbef38",
    "20261222": "3e48dc597300ee633d457970c783e7b504c5a1b07fbc46f33f9e6bfbe8e967f5",
    "20261223": "02046d4b184b3864eba23041e95e7f50bf74729cc9c5788701e43c401460178a",
    "20261224": "85ad479ab72c70f32d48410ed5895d94f0a352dd668c95c9b3c9c4f81e55f65d",
    "20261225": "8f9de772ef1964e8b4d0cf70b790cc5b11d810f58f100fd1d4b4fb4b07baaf09",
    "20261226": "81c2b0a7ca760ff3f949559a568bbabbe5c1700f1b40de075d9a56b8ad6853eb",
    "20261227": "354740e221f122c3f69675cb21f27de883dcf986f1d7c9ed2378db6812dcc6a6",
    "20261228": "3c745e340a2f4ddb1ff87c86d91292e7527c833a799c8e0b3279ac69e251b1fe",
    "20261229": "67ae7504e8a72f7376b563ca9ed4826169deb58aad2d810706f8bd2ab40ee00c",
    "20261230": "f8ed3815154ee1b96439ee78693df4668379aa54b5f91e1303290a2ace53d290",
}
LANGS = ("en", "zh-Hant", "zh-Hans")


def documents(root, year):
    days = {}
    for ym, pin in PINS.items():
        if not ym.startswith(str(year) + "12"):
            continue
        raw = (root / (ym + ".zip")).read_bytes()
        need(digest(raw) == pin)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            need(sum(x.file_size for x in z.infolist()) < 155000000)
            for path in z.namelist():
                if not path.endswith(".json"):
                    continue
                match = re.fullmatch(
                    r"(\d{8})-(\d{4})-pricewatch[.]json", path.split("/")[-1]
                )
                need(match and match[1].startswith(ym))
                d = date.fromisoformat(match[1]).day
                tm = int(match[2])
                need(tm < 2400 and tm % 100 < 60)
                if d not in days or tm > days[d][0]:
                    days[d] = (tm, z.read(path))
    for d, (tm, raw) in sorted(days.items()):
        yield d, tm, json.loads(raw.decode("utf-8-sig"))


def compact(lang, text):
    parsed = tool.parse(lang, text)
    return [parsed[2], parsed[3]] if parsed else None


def phrases(row):
    return tuple(
        tool.TERMS[lang][item[0]][0] + item[1] + tool.TERMS[lang][item[0]][1]
        if item
        else "?"
        for lang, item in enumerate(row)
    )


def records(rows, totals):
    prices, offers = defaultdict(list), defaultdict(list)
    for item in rows:
        totals["products"] += 1
        code = item["code"]
        need(type(code) in (str, int) and code != "")
        totals["numericCodes"] += type(code) is int
        key = tuple(
            item[k]["en"] for k in ("brand", "name", "cat1Name", "cat2Name", "cat3Name")
        )
        for p in item["prices"]:
            totals["prices"] += 1
            prices[code, p["supermarketCode"]].append((price(p["price"]), key))
        for o in item["offers"]:
            totals["offers"] += 1
            offers[code, o["supermarketCode"]].append(
                tuple(o.get(lang) for lang in LANGS)
            )
    totals["orphanKeys"] += len(offers.keys() - prices.keys())
    totals["noOfferKeys"] += len(prices.keys() - offers.keys())
    totals["duplicatePriceKeys"] += sum(len(v) > 1 for v in prices.values())
    totals["duplicateOfferKeys"] += sum(len(v) > 1 for v in offers.values())
    for key, by_key in prices.items():
        labels = offers.get(key, [])
        if len(by_key) != 1 or len(labels) > 1:
            continue
        ((unit, identity),) = by_key
        if not unit:
            totals["badPrice"] += 1
            continue
        totals["valid"] += 1
        if labels:
            totals["withOffer"] += 1
            yield key, identity, unit, [compact(i, s) for i, s in enumerate(labels[0])]
        else:
            yield key, identity, unit, None


def extract(root, year):
    labels = {}
    counts = Counter()
    series = defaultdict(list)
    changed = set()
    times = {}
    for d, tm, rows in documents(root, year):
        times[str(d)] = tm
        for key, current, unit, offer in records(rows, counts):
            if labels.setdefault(key, current) != current:
                changed.add(key)
            if key in changed:
                counts["afterIdentityChange"] += 1
            series[key].append([d, unit, offer, int(key in changed)])
    return {
        "times": times,
        "counts": dict(counts),
        "traces": [series[k] for k in sorted(series, key=encode)],
    }


def build(root):
    return {
        "url": URL,
        "source": SOURCE,
        "pins": PINS,
        "year": {str(y): extract(root, y) for y in (2024, 2025, 2026)},
    }


def load():
    raw = FILE.read_bytes()
    need(digest(raw) == PIN)
    obj = json.loads(gzip.decompress(raw))
    need(obj["pins"] == PINS and obj["source"] == SOURCE and obj["url"] == URL)
    return obj


if __name__ == "__main__":
    if sys.argv[1:] == ["--capture"]:
        data = build(DATA)
        blob = gzip.compress(encode(data), mtime=0, compresslevel=9)
        with FILE.open("xb") as f:
            f.write(blob)
        print(digest(blob))
    else:
        data = load()
        if sys.argv[1:] == ["--raw"]:
            need(data == build(DATA))
        else:
            need(len(sys.argv) == 1)
    for y, block in data["year"].items():
        print(y, len(block["times"]), len(block["traces"]), block["counts"])

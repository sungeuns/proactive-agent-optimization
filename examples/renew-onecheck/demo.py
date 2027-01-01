"""A disposable local demo. Never touches a real store or a notification API."""

import json
import runpy
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace


def module(name):
    return SimpleNamespace(
        **runpy.run_path(str(Path(__file__).with_name(name + ".py")))
    )


def publish(offer, code, until):
    stamp = datetime.fromtimestamp(until // 1000, timezone.utc).isoformat()
    html = offer.price.part("del", "Original price was", "120,000", "")
    html += offer.price.part("ins", "Current price is", "96,000", "")
    html += f' <time datetime="{stamp}">{stamp}</time>'
    spec = {"@type": "UnitPriceSpecification", "priceCurrency": "KRW"}
    raw = json.dumps(
        {
            "@type": "Offer",
            "priceSpecification": [
                dict(spec, price="96000"),
                dict(spec, price="120000", priceType="https://schema.org/ListPrice"),
            ],
            "price": "96000",
            "priceCurrency": "KRW",
            "availability": "https://schema.org/InStock",
            "validThrough": stamp,
        }
    )
    return [offer.encode(html, "html", code), offer.encode(raw, "json", code)]


def play(folder):
    inbox = module("inbox")
    share = inbox.share
    offer = module("offer")
    watch = folder / "demo.json"
    db = folder / "local.db"
    for index, code in enumerate(("H7", "H7", "K2")):
        now = share.agent.clock()
        doc = share.agent.example(now)
        row = doc["watches"][0]
        doc["watches"] = [row]
        row["until"] = (now // 1000 + 120 + index * 60) * 1000
        watch.write_text(json.dumps(doc), encoding="utf-8")
        html, raw = publish(offer, code, row["until"])
        barrier = Barrier(12, timeout=10)

        def worker(lane, html=html, raw=raw, row=row, barrier=barrier, now=now):
            item = offer.read(html, "html") if lane % 2 else offer.read(raw, "json")
            key = {"sku": row["sku"], "event": item["event"]}
            barrier.wait()
            claim = share.request(
                db, watch, dict(key, op="claim", ttl=5000, receivedAt=now)
            )
            if claim["state"] in ("wait", "done"):
                return 0
            share.need(claim["state"] == "owner")
            # Synthetic independent quote. No customer action.
            share.need(item["unit"] + 4000 == 100000 and item["until"] == row["until"])
            result = share.request(
                db,
                watch,
                dict(key, op="resolve", token=claim["token"], verdict="accept"),
            )
            share.need(result["state"] == "won")
            return 1

        with ThreadPoolExecutor(max_workers=12) as pool:
            count = sum(pool.map(worker, range(12)))
        share.need(count == (1, 0, 1)[index])
        print(f"{index + 1}판 {code} · 비서 12개 · 모의 검산 {count}회")
        pending = inbox.read(db, watch)
        expected = [{"sku": "OW-A", "event": code}] if count else []
        share.need(pending == {"state": "ready", "items": expected})
    print("승인 직후 표시가 중단됐다고 가정합니다. 복구함", pending["items"])
    row["state"] = "revoked"
    watch.write_text(json.dumps(doc), encoding="utf-8")
    share.need(inbox.read(db, watch) == {"state": "ready", "items": []})
    print("관심 철회 후 복구함 0건 · 실제 발송 0건")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        play(Path(tmp).resolve())

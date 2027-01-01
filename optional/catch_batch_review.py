"""Cross-check the screen timelines and vary only the disclosed expiry set."""

import base64
import json
import zlib

from . import catch_batch as live

REPEAT = live.FILE.with_name("catch-batch-repeat.json")
need, exact, w = live.need, live.exact, live.w


def crosscheck(doc):
    ref = json.loads(live.prev.FILE.read_bytes())["templates"]
    exact(doc["templates"], ref)
    frames = json.loads(zlib.decompress(base64.b64decode(doc["frames"], validate=True)))
    last = doc["stamp"]
    for sku in live.SKUS:
        samples = frames[sku]
        rows = [live.screen._expand(samples[k]["trace"]) for k in live.LANES]
        # One thread reads all four frame buffers for this SKU in order.
        last_pixel = 0
        for group in zip(*rows, strict=True):
            for start, _, stop in group:
                need(last_pixel <= start <= stop)
                last_pixel = stop
        now = doc["decisions"][sku]["entry"]["now_ms"]
        need(last <= now)
        last = now
        for k in live.LANES:
            for start, _, end in samples[k]["sends"]:
                need(last <= start <= end < samples[k]["clear"])
                last = end
    need(last <= min(b["start"] for b in doc["control"]))
    need(doc["short_jobs"][0]["at"] <= doc["closed"]["start"])
    need(doc["closed"]["end"] <= min(r["at"] for r in doc["end_jobs"]))
    for row in doc["before_view"] + doc["after_view"]:
        obj = w.read(live.reader.SCRIPT.fullmatch(row["script"])[1].encode())
        offer = obj["offers"][0]
        need(offer["priceSpecification"][-1]["price"] == "120000")
        need(offer["availability"] == "https://schema.org/InStock")
        need(offer["seller"]["name"] == "Offline lab")
        if row["sale"]:
            need(
                row["html"].count("<bdi>") == 2
                and row["html"].count("<ins ") == 1
                and row["html"].count("<del ") == 1
            )
            need(offer["validThrough"].endswith("+09:00"))
        else:
            need(
                "<del" not in row["html"].lower()
                and "<ins" not in row["html"].lower()
                and row["html"].count("<bdi>") == 1
                and "<bdi>120,000<span " in row["html"]
            )
            need("validThrough" not in offer and "validFrom" not in offer)


def sweep(doc, eligible):
    scores = {lane: dict.fromkeys(("good", "bad", "miss"), 0) for lane in live.LANES}
    for mask in range(64):
        for n, view in enumerate(doc["after_view"]):
            sku = view["sku"]
            expected = sku in eligible
            original = doc["decisions"][sku]["entry"]
            known = doc["rows"][n]["end_ms"] if mask & (1 << n) else None
            entry = original | {
                "verified": original["verified"] | {"announced_end_ms": known}
            }
            for lane in live.LANES:
                found = live.outcome(lane, entry, view) == "matched"
                if expected:
                    scores[lane]["good" if found else "miss"] += 1
                elif found:
                    scores[lane]["bad"] += 1
    return scores


def verify(doc):
    report = live.verify(doc)
    crosscheck(doc)
    return {"live": report, "sweep": sweep(doc, report["eligible"])}


def pair():
    docs = [json.loads(f.read_bytes()) for f in (live.FILE, REPEAT)]
    reports = list(map(verify, docs))
    need(docs[0]["t"] + 11000 < docs[1]["t"])
    exact(reports[0]["live"]["report"], reports[1]["live"]["report"])
    exact(reports[0]["sweep"], reports[1]["sweep"])
    return reports


if __name__ == "__main__":
    print(pair())

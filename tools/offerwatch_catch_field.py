"""Matched public HTML and JSON-LD examples. Only the documented local profile."""

import datetime as dt
import xml.etree.ElementTree as ET

from tools import offerwatch_catch_bridge as agent
from tools import offerwatch_catch_delta as delta

need = agent.check
IDENTIFIER = "offerwatch.campaign"
CONTEXT = {"@vocab": "https://schema.org/", "ow": "https://example.org/offerwatch#"}
META = ("version", "store", "channel", "currency", "at")
SCOPE = ("store", "channel", "currency")
VISIBLE = ("sku", "price", "start", "end", "active")
LABELS = ("html", "jsonld", "html_id", "jsonld_id")


def iso(value):
    return dt.datetime.fromtimestamp(value, dt.timezone.utc).isoformat()


def seconds(text):
    need(type(text) is str and text.endswith("+00:00"))
    n = int(dt.datetime.fromisoformat(text).timestamp())
    need(iso(n) == text)
    return n


def columns(board, with_id):
    keys = (*VISIBLE, "episode") if with_id else VISIBLE
    return dict(
        delta.meta(board), offers=[{k: r[k] for k in keys} for r in board["offers"]]
    )


def markup(board, with_id):
    """Codes and prices were restricted before interpolation. No script or remote content."""
    store, channel, currency = agent.context(board)
    parts = [
        '<html lang="ko"><head><meta charset="utf-8" /><title>할인 목록</title></head><body>',
        f"<main><h1>{store} · {channel} · {currency}</h1><p>관측 <time>{iso(board['at'])}</time></p>",
    ]
    for r in board["offers"]:
        parts.extend(
            [
                f"<article><h2>{r['sku']}</h2>",
                f"<p>{r['price']:,}원</p>",
                f"<p><time>{iso(r['start'])}</time> ~ <time>{iso(r['end'])}</time> 직전까지</p>",
                "<p>" + ("진행" if r["active"] else "중지") + "</p>",
            ]
        )
        if with_id:
            parts.append(f"<p>회차 {r['episode']}</p>")
        parts.append("</article>")
    parts.append("</main></body></html>")
    return "\n".join(parts).encode()


def jsonld(board, with_id):
    data = {
        "@context": CONTEXT,
        "@type": "ItemList",
        "ow:store": board["store"],
        "ow:channel": board["channel"],
        "ow:currency": board["currency"],
        "ow:observed": iso(board["at"]),
        "itemListElement": [],
    }
    for r in board["offers"]:
        entry = {
            "@type": "Offer",
            "itemOffered": {"@type": "Product", "sku": r["sku"]},
            "price": r["price"],
            "priceCurrency": board["currency"],
            "validFrom": iso(r["start"]),
            "validThrough": iso(r["end"] - 1),
            "ow:active": r["active"],
        }
        if with_id:
            entry["identifier"] = {
                "@type": "PropertyValue",
                "propertyID": IDENTIFIER,
                "value": r["episode"],
            }
        data["itemListElement"].append(entry)
    return agent.encode(data)


def render(board, kind):
    need(kind in LABELS)
    fn = markup if kind.startswith("html") else jsonld
    raw = fn(delta.canonical(board), kind.endswith("_id"))
    need(len(raw) <= agent.LIMIT)
    return raw


def structured(raw, with_id):
    obj = agent.read(raw)
    need(obj["@context"] == CONTEXT and obj["@type"] == "ItemList")
    offers = []
    for item in obj["itemListElement"]:
        row = {
            "sku": item["itemOffered"]["sku"],
            "price": item["price"],
            "active": item["ow:active"],
            "start": seconds(item["validFrom"]),
            "end": seconds(item["validThrough"]) + 1,
        }
        if with_id:
            row["episode"] = item["identifier"]["value"]
        offers.append(row)
    return {
        "version": 1,
        "store": obj["ow:store"],
        "channel": obj["ow:channel"],
        "currency": obj["ow:currency"],
        "at": seconds(obj["ow:observed"]),
        "offers": offers,
    }


def visible(raw, with_id):
    need(
        raw.startswith(b"<html ")
        and b"<!" not in raw
        and b"&" not in raw
        and b"\x00" not in raw
    )
    try:
        doc = ET.fromstring(raw.decode())
    except ET.ParseError:
        raise ValueError("Invalid HTML sample") from None
    store, channel, currency = doc.findtext("body/main/h1").split(" · ")
    offers = []
    for block in doc.findall("body/main/article"):
        price, window, live, *other = block.findall("p")
        begin, end = window.findall("time")
        row = {
            "sku": block.findtext("h2"),
            "price": int(price.text[:-1].replace(",", "")),
            "start": seconds(begin.text),
            "end": seconds(end.text),
            "active": live.text == "진행",
        }
        if with_id:
            row["episode"] = other[0].text.removeprefix("회차 ")
        offers.append(row)
    return {
        "version": 1,
        "store": store,
        "channel": channel,
        "currency": currency,
        "at": seconds(doc.findtext("body/main/p/time")),
        "offers": offers,
    }


def parse(raw, kind):
    """Exact round trip rejects unrecognized terms, ambiguous fields and partial records."""
    need(kind in LABELS and type(raw) is bytes and 0 < len(raw) <= agent.LIMIT)
    with_id = kind.endswith("_id")
    try:
        obj = (visible if kind.startswith("html") else structured)(raw, with_id)
        full = (
            obj
            if with_id
            else dict(obj, offers=[dict(r, episode="unknown") for r in obj["offers"]])
        )
        need(render(full, kind) == raw)
        return obj
    except (*delta.ERRORS, OSError):
        raise ValueError("Unrecognized sample document") from None


def policy(prior, interest):
    agent.fields(interest, ("limit", "order", "reviewed", "consent"))
    agent.num(interest["limit"])
    need(type(interest["consent"]) is bool)
    order = interest["order"]
    need(type(order) is list and 1 <= len(order) <= 1000)
    for sku in order:
        agent.name(sku)
    need(len(set(order)) == len(order))
    reviewed = interest["reviewed"]
    need(type(reviewed) is dict and reviewed.keys() <= set(order))
    for episodes in reviewed.values():
        need(type(episodes) is list and len(episodes) <= 1000)
        for key in episodes:
            agent.name(key)
        need(len(set(episodes)) == len(episodes))
    agent.validate(prior)
    return reviewed


def ranked(prior, current, interest, now):
    reviewed = policy(prior, interest)
    agent.num(now)
    agent.validate(
        current,
        "episode" if any("episode" in row for row in current["offers"]) else "terms",
    )
    need(agent.context(prior) == agent.context(current))
    need(prior["at"] < current["at"] and 0 <= now - current["at"] * 1000 < 5000)
    if not interest["consent"]:
        return []
    old, new = delta.rows(prior), delta.rows(current)
    candidates = []
    for index, sku in enumerate(interest["order"]):
        row = new.get(sku)
        if (
            not row
            or not row["active"]
            or row["price"] > interest["limit"]
            or row["end"] * 1000 <= now + agent.RESERVE
            or row.get("episode") in reviewed.get(sku, [])
        ):
            continue
        changed = sku not in old or any(old[sku][k] != row[k] for k in VISIBLE)
        candidates.append((not changed, index, sku))
    return [sku for _, _, sku in sorted(candidates)]


def trial(prior, current, interest, budget, now, checkout):
    """Check individual quotes in reader order. The caller owns consent and clock."""
    agent.num(budget, 1, 1000)
    candidates = ranked(prior, current, interest, now)
    responses = []
    card = None
    for sku in candidates[:budget]:
        answer = checkout(sku)
        agent.fields(answer, ("quote", "now", "consent"))
        need(type(answer["consent"]) is bool)
        agent.num(answer["now"], now)
        if not answer["consent"]:
            responses.append([sku, "withdrawn"])
            break
        if answer["now"] - current["at"] * 1000 >= 5000:
            responses.append([sku, "stale"])
            break
        state = {
            "allowed": True,
            "last": now,
            "pending": {"ticket": 1, "after": now, "row": agent.pick(current, sku)},
            "sku": sku,
            "scope": agent.context(current),
            "limit": interest["limit"],
            "reviewed": [[e] for e in interest["reviewed"].get(sku, [])],
            "mode": "cart",
        }
        out = agent.checkout(state, 1, answer["quote"], answer["now"])
        responses.append([sku, out["status"]])
        if out["status"] == "local_card":
            card = out
            break
        now = answer["now"]
    return {"candidates": len(candidates), "checks": responses, "card": card}

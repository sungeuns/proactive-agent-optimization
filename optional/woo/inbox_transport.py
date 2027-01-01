"""Local WPC SMTP delivery into a pair of ephemeral IMAP inboxes. No external endpoints."""

import json
import re
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser

from optional.native_trials import now
from pao.core import require

from .receipt_trial import wait


class Body(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = None
        self.parts = []
        self.blocks = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            require(self.hidden is None)
            self.hidden = tag
            if tag == "script":
                require(dict(attrs).get("type") == "application/ld+json")
                self.blocks.append("")

    def handle_endtag(self, tag):
        if tag == self.hidden:
            self.hidden = None

    def handle_data(self, data):
        if self.hidden == "script":
            self.blocks[-1] += data
        elif self.hidden is None:
            self.parts.append(data)


def check(raw, index, extra, end):
    # Recognize only this fixture. A successful parse is not authorization to send.
    require(type(raw) is bytes and 0 < len(raw) <= 65536)
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    require(
        not msg.defects
        and not msg.is_multipart()
        and msg.get_content_type() == "text/html"
    )
    require(msg.get_content_charset() == "utf-8")
    for k, v in [
        ("To", f"buyer{index}@example.invalid"),
        ("From", "Offline lab <owner@example.invalid>"),
        ("Subject", "Price drop alert for Example UTC"),
    ]:
        require(msg.get_all(k, []) == [v])
    body = Body()
    body.feed(msg.get_content())
    body.close()
    text = " ".join(" ".join(body.parts).split())
    require(body.hidden is None and len(body.blocks) == int(extra))
    require(
        re.findall(r"([0-9,]+)\s*₩", text) == ["100,000"]
        and "Example UTC 100,000" in text
    )
    if extra:
        require(
            json.loads(body.blocks[0])
            == {
                "@context": "https://schema.org",
                "@type": "Product",
                "sku": "UTC",
                "name": "Example UTC",
                "offers": {
                    "@type": "Offer",
                    "price": "100000",
                    "priceCurrency": "KRW",
                    "validThrough": datetime.fromtimestamp(
                        end, tz=timezone.utc
                    ).strftime("%Y-%m-%dT%H:%M:%SZ"),
                },
            }
        )
    return {"bytes": len(raw), "structured": extra, "price": 100000}


def select(m):
    ok, counts = m.select(readonly=True)
    require(ok == "OK" and len(counts) == 1)
    tag, values = m.response("UIDVALIDITY")
    require(tag == "UIDVALIDITY" and len(values) == 1 and values[0].isdigit())
    return int(counts[0]), int(values[0])


def ids(m, last):
    ok, parts = m.uid("SEARCH", None, "UID", f"{last + 1}:*")
    require(ok == "OK" and len(parts) == 1)
    result = [int(n) for n in parts[0].split() if int(n) > last]
    require(result == sorted(set(result)))
    return result


def fetch(m, uid):
    ok, data = m.uid("FETCH", str(uid), "(UID FLAGS BODY.PEEK[])")
    require(ok == "OK")
    (pair,) = [x for x in data if isinstance(x, tuple)]
    head, body = pair
    require(
        re.search(rb"UID ([0-9]+) ", head)[1] == str(uid).encode()
        and b"\\Seen" not in head
    )
    return body


def checkpoint(box, index):
    with box.connect(index) as m:
        count, valid = select(m)
        seq = ids(m, 0)
        require(len(seq) == count)
        return valid, max(seq, default=0)


def watch(box, index, prior, structured, base, resume, kind, phase):
    valid, last = prior
    searches = []
    arrivals = []
    record = {"read": None, "search": searches, "exists": arrivals, "found_by": None}

    def stamp():
        return now() - base

    def examine(reason):
        start = stamp()
        new = ids(m, last)
        searches.append([start, stamp(), len(new)])
        if not new:
            return False
        (uid,) = new
        body = fetch(m, uid)
        proof = check(body, index, structured, base // 1000 + 6)
        record.update(read=stamp(), found_by=reason, body=proof)
        return True

    wait(base, resume if resume else -850)
    record["connect"] = stamp()
    with box.connect(index) as m:
        n, epoch = select(m)
        require(epoch == valid)
        record.update(selected=stamp(), existing=n)
        if kind in ("poll", "often"):
            for when in (phase,) if kind == "poll" else (900, 2200, 3700, 4700):
                # Polling clients also spend a disconnected interval away.
                if when < resume:
                    continue
                wait(base, when)
                if examine("poll"):
                    break
        elif not (kind in ("sync", "typed") and examine("select")):
            require(kind in ("sync", "typed", "signal", "observer"))
            # IDLE is an edge. Reconcile UIDs after leaving the command.
            while stamp() < 5250:
                with m.idle(duration=max(0.01, (5250 - stamp()) / 1000)) as responses:
                    for typ, _ in responses:
                        if typ == "EXISTS":
                            arrivals.append(stamp())
                            break
                    else:
                        break
                if kind == "observer" or examine("idle"):
                    break
    return record

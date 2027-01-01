"""Loopback delivery of fixed public pages. No real users, orders or alerts."""

import argparse
import json
import re
import smtplib
from email import policy
from email.parser import BytesParser

from pao.core import require
from tools import digest
from tools import digest_groups as groups

from .inbox_lab import HOST, PIN, ROOT, lab
from .inbox_lab_trial import select_inbox

REPORT = ROOT / "results/digest-delivery.json"
N = 10709
CASES = ((384, 20000), (80, 4000))
NAMES = ("one", "all", "early", "late", "both", "catalog")
FROM = "shop@example.invalid"
WATCH = [30, N - 1]
UNTIL = "2030-02-10T03:00:00Z"
AT = "2030-02-10T02:50:00Z"


def fixture(width, limit):
    catalog = [f"SKU-{i:05}" for i in range(N)]
    seller = {
        "width": width,
        "limit": limit,
        "until": UNTIL,
        "catalog": catalog,
        "offers": [[k, 100000 + i] for i, k in enumerate(catalog)],
    }
    pack = groups.publish(seller)
    local = {
        "synthetic_approved": True,
        "at": AT,
        "catalog": catalog,
        "width": width,
        "watch": [catalog[i] for i in WATCH],
    }
    return pack, local


def streams(pack):
    width = pack["width"]
    pages = [(p["group"], p["body"]) for p in pack["pages"]]
    first = pages[0][1].split("\r\n")[:2]
    rows = (line for _, page in pages for line in page.split("\r\n")[2:-2])
    body = "\r\n".join([*first, *rows, "</table>", ""])
    require(body.count("<tr>") == N)
    early, late = (pages[i // width] for i in WATCH)
    listing = f"Width {width}\r\n" + "".join(k + "\r\n" for k in pack["catalog"])
    return [[(0, body)], pages, [early], [late], [early, late], [(0, listing)]]


def payload(index, width, group, body):
    kind = "plain" if NAMES[index] == "catalog" else "html"
    return (
        f"From: {FROM}\r\nTo: buyer{index}@example.invalid\r\n"
        f"Subject: KR digest / {width} / {group:03}\r\nMIME-Version: 1.0\r\n"
        f'Content-Type: text/{kind}; charset="us-ascii"\r\n'
        "Content-Transfer-Encoding: 7bit\r\n\r\n" + body
    ).encode("ascii")


def fetch(box, index, cursor, messages):
    with box.connect(index) as m:
        total, epoch = select_inbox(m)
        require(epoch > 0 and total == cursor + len(messages))
        status, values = m.uid("FETCH", f"{cursor + 1}:{total}", "(UID BODY.PEEK[])")
        require(status == "OK")
        bodies = {}
        for item in values:
            if not isinstance(item, tuple):
                require(item == b")")
                continue
            name, raw = item
            uid = int(re.search(rb"UID ([0-9]+) ", name)[1])
            require(uid not in bodies)
            bodies[uid] = raw
        require(sorted(bodies) == list(range(cursor + 1, total + 1)))
        require(m.uid("SEARCH", None, "SEEN") == ("OK", [b""]))
    out = []
    for uid, source in enumerate(messages, cursor + 1):
        raw = bodies[uid]
        require(
            raw.endswith((source, source[:-2])),
            str((len(raw), len(source), raw[-12:], source[-12:])),
        )
        m = BytesParser(policy=policy.default).parsebytes(raw)
        require(
            not m.defects
            and not m.is_multipart()
            and m["To"] == f"buyer{index}@example.invalid"
        )
        body = m.get_payload(decode=True).decode("ascii")
        out.append((raw, body))
    return out


def trials(box, smtp):
    results = []
    cursors = [0] * len(NAMES)
    for width, limit in CASES:
        pack, local = fixture(width, limit)
        per = {}
        for i, stream in enumerate(streams(pack)):
            raw = [payload(i, width, g, b) for g, b in stream]
            for mail in raw:
                require(not smtp.sendmail(FROM, f"buyer{i}@example.invalid", mail))
            received = fetch(box, i, cursors[i], raw)
            cursors[i] += len(raw)
            per[NAMES[i]] = record(i, pack, local, stream, received)
            print(
                width, NAMES[i], len(stream), per[NAMES[i]]["messages"][0], flush=True
            )
        results.append(per)
    with box.connect(7) as other:
        require(select_inbox(other)[0] == 0)
    return {"pin": PIN, "rows": results, "unrelated": 0, "seen": 0}


def status(local, pack):
    try:
        return groups.pick(local, pack)["status"]
    except ValueError:
        return "rejected"


def endline(body):
    return body + "\r\n" if body.endswith("</table>") else body


def record(i, pack, local, stream, received=None, stored=None):
    keys = local["watch"]
    expected = (
        keys[:1] if NAMES[i] == "early" else keys[1:] if NAMES[i] == "late" else keys
    )
    measured = []
    hints = {}
    restored = []
    listed = 0
    for j, (g, orig) in enumerate(stream):
        sent = len(payload(i, pack["width"], g, orig))
        if received is not None:
            raw, body = received[j]
            size = len(raw)
            require(orig == body or orig[:-2] == body)
        else:
            size = stored["messages"][j][1]
            length = stored["messages"][j][2]
            body = orig[:length]
        measured.append([sent, size, len(body)])
        if NAMES[i] == "catalog":
            require(body.splitlines()[1:] == pack["catalog"])
            listed = len(body[: pack["limit"]].split("\r\n")[:-1]) - 1
            continue
        data = digest.inspect(body, "table", pack["limit"])
        require(
            hints.keys().isdisjoint(data)
            and all(val == 100000 + int(k[4:]) for k, val in data.items())
        )
        require(body.startswith(f"<p>KRW | Ends {UNTIL}</p>\r\n"))
        hints.update(data)
        if g:
            require(all(int(k[4:]) // pack["width"] + 1 == g for k in data))
            restored.append({"group": g, "count": len(data), "body": body})
    res = {
        "messages": measured,
        "read": len(hints),
        "catalog_prefix": listed,
        "observed": [[k, hints[k]] for k in expected if k in hints],
    }
    if NAMES[i] == "all":
        rebuilt = pack | {"pages": restored}
        res["raw_pick"] = status(local, rebuilt)
        rebuilt = rebuilt | {
            "pages": [p | {"body": endline(p["body"])} for p in restored]
        }
        res["picked"] = [
            groups.pick(local | {"watch": watch}, rebuilt)
            for watch in (keys[:1], keys[1:], keys)
        ]
    return res


def measure():
    with (
        lab(8) as box,
        smtplib.SMTP(HOST, box.smtp, local_hostname="localhost", timeout=8) as smtp,
    ):
        return trials(box, smtp)


def mutations(pack, local):
    pages = pack["pages"]
    rest = pages[:-1]
    adjusted = pack | {"pages": rest, "count": pack["count"] - pages[-1]["count"]}
    return {
        "reordered": status(local, pack | {"pages": [pages[1], pages[0], *pages[2:]]}),
        "changed": status(local, pack | {"catalog": list(reversed(pack["catalog"]))}),
        "missing": status(local, pack | {"pages": rest}),
        "subset": status(local, pack | {"pages": [pages[0], pages[-1]]}),
        "recounted": groups.pick(local, adjusted)["absent"],
    }


def verify(data):
    require(data.keys() == {"pin", "rows", "unrelated", "seen"})
    require(data["pin"] == PIN and data["unrelated"] == data["seen"] == 0)
    result = {}
    for (width, limit), per in zip(CASES, data["rows"], strict=True):
        pack, local = fixture(width, limit)
        require(per.keys() == set(NAMES))
        summary = {}
        for i, stream in enumerate(streams(pack)):
            row = per[NAMES[i]]
            require(len(row["messages"]) == len(stream))
            for (g, body), obs in zip(stream, row["messages"], strict=True):
                size = len(payload(i, width, g, body))
                require(obs == [size, size + 128, len(body) - 2])
            require(row == record(i, pack, local, stream, stored=row))
            summary[NAMES[i]] = [
                len(stream),
                sum(x[0] for x in row["messages"]),
                sum(x[1] for x in row["messages"]),
                row["read"],
                row["catalog_prefix"],
            ]
        for k, w in zip(("early", "late", "both"), per["all"]["picked"], strict=True):
            require(w["hints"] == per[k]["observed"] and not w["absent"])
        summary["faults"] = mutations(pack, local)
        result[width] = summary
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    if args.measure:
        require(not REPORT.exists())
    result = measure() if args.measure else json.loads(REPORT.read_bytes())
    print(json.dumps(verify(result)))
    if args.measure:
        with REPORT.open("x") as f:
            f.write(json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n")

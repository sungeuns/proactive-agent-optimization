"""Compare complete public deliveries with a pre-existing first edition, including checks."""

import json
from hashlib import sha256
from pathlib import Path

from tools import offerwatch_renew_firstbasket_link as link

codec, book, need = link.codec, link.book, link.need
OUT = (
    Path(__file__).resolve().parents[1]
    / "results/catch-renew-firstbasket-transfer.json"
)


def catalog(n, edits):
    frames = []
    for j in range(9):
        items = []
        for i in range(n):
            if j and (i * 37 + j * 19) % n >= edits:
                continue
            label = sha256(str(i).encode()).hexdigest()[:16]
            number = int(label[:6], 16)
            price = 2000 + (number + 787 * j) % 67000
            items.append([i + 1, label, price])
        frames.append([j + 1, 1900000000 + 10 * j, 5000 + j % 2, 110000 + j % 3, items])
    return {
        "format": book.FORMAT,
        "shop": "trial",
        "series": "winter",
        "until": 1900000120,
        "from": 0,
        "to": len(frames),
        "frames": frames,
    }


def measure(doc):
    old = book.cut(doc, 1)
    auto = link.write(doc, 1)
    positioned = link.positions(doc, 1)
    direct = codec.compress(
        [link.DIRECT, book.checkpoint(old), 1, doc["frames"][1:], book.checkpoint(doc)]
    )
    for raw in [positioned, direct, auto]:
        need(link.read(raw, old) == doc)
    need(len(auto) == min(len(direct), len(positioned)))
    editions = []
    for i, t, fee, threshold, items in book.snapshots(doc):
        if i > 1:
            editions.append(
                [
                    i,
                    t,
                    fee,
                    threshold,
                    [[key, name, p] for name, (key, p) in items.items()],
                ]
            )
    return {
        "editions": len(codec.compress(editions)),
        "jsonSuffix": len(codec.compress(book.packet(doc, 1))),
        "positions": len(positioned),
        "direct": len(direct),
        "selected": len(auto),
        "method": codec.decompress(auto)[0],
    }


def results():
    return {
        key: measure(doc)
        for key, doc in [
            ("example", link.confirm.cli.demo()),
            *(
                (str(n) + "-" + str(e), catalog(n, e))
                for n in (10, 100, 1000)
                for e in sorted({0, 1, n // 10, n})
            ),
        ]
    }


def check():
    reference = json.loads(OUT.read_bytes())
    current = results()
    need(current == reference)
    return current


if __name__ == "__main__":
    print(json.dumps(check()))

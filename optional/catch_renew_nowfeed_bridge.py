"""Exercise the packaged CLI against frozen carts. Optional reader runs use loopback."""

import io
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from . import catch_renew_nowfeed_drop as d
from . import catch_renew_nowfeed_kit as kit
from .catch_renew_nowfeed import CAP, CHANNEL, codec, need, qp, rss, wire

m = d.m
DATA = d.DATA.with_name("catch-renew-nowfeed-bridge.json")


def lines(values):
    return b"".join(qp.encode(v) + b"\n" for v in values)


def run(app, raw, *args):
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-S", str(app), *args],
        input=raw,
        capture_output=True,
        timeout=10,
        check=True,
    )
    need(not result.stderr)
    return result.stdout


def site_zip(app, base, prices):
    with zipfile.ZipFile(
        io.BytesIO(
            run(
                app,
                lines(prices),
                "build",
                base,
                CHANNEL,
                "--approve-public-history",
                "--drops",
            )
        )
    ) as z:
        need(z.testzip() is None)
        return {n: z.read(n) for n in z.namelist()}


def observed():
    data = d.frozen()
    stats = d.score(data)
    rows = data["trial"]
    cart = [codec.extract(r["source"].encode(), "json") for r in rows]
    prices = [{"at": q["at"], "amount": q["quote"]["basket_minor"]} for q in cart]
    frames = [r["published"] for r in rows if r["published"]]
    wanted = [0] + stats["stats"]["private"]["checks"]
    return rows, prices, frames, wanted


def compare(app, base):
    rows, prices, frames, wanted = observed()
    site = site_zip(app, base, prices)
    need(
        site
        == {
            "atom.xml": wire.atom(base, frames[-1]),
            "drops.jsonl": lines(r["note"] for r in rows if r["note"]),
        }
        | {wire.link(f, "both"): wire.article(f) for f in frames}
    )
    candidates = run(app, site["drops.jsonl"], "filter", CHANNEL, str(CAP))
    need(candidates == lines(rows[t]["note"] for t in wanted[1:]))
    readings = []
    for t in wanted:
        r = rows[t]
        v = codec.extract(r["verify"].encode(), "json")["quote"]["basket_minor"]
        readings.append(
            {
                "article": site[wire.link(r["published"], "both")].decode(),
                "confirmed": v,
            }
        )
    results = run(app, lines(readings), "watch", CHANNEL, str(CAP))
    need(
        results
        == lines(
            {
                "rev": rows[t]["published"]["rev"],
                "candidate": bool(t),
                "decision": rows[t]["answer"]["private"],
            }
            for t in wanted
        )
    )
    return {
        "app": m.plug.sha(app.read_bytes()),
        "source": d.PIN,
        "articles": len(frames),
        "changes": len(site["drops.jsonl"].splitlines()),
        "candidates": len(wanted) - 1,
        "readings": m.plug.sha(results),
    }


def live():
    m.HERE.mkdir(exist_ok=True, parents=True)
    rows, prices, _, wanted = observed()
    with tempfile.TemporaryDirectory(dir=m.HERE) as tmp, rss.local() as site:
        folder = Path(tmp) / "readers"
        m.init(folder)
        app = Path(tmp) / "NowFeed.pyz"
        app.write_bytes(kit.app())
        base = site.base + "both/"
        result = compare(app, base)
        result["runs"] = []
        before = {}
        for t in wanted:
            files = site_zip(app, base, prices[: t + 1])
            need(
                all(
                    n in files and b == files[n]
                    for n, b in before.items()
                    if n.endswith(".html")
                )
            )
            before = files
            for n, b in files.items():
                if n != "drops.jsonl":
                    site.pages["/both/" + n] = (
                        "application/atom+xml" if n == "atom.xml" else "text/html",
                        b.decode(),
                    )
            site.pages["/both/"] = ("text/html", '<a href="atom.xml">Subscribe</a>')
            trace = {"save": t}
            for host in m.HOSTS:
                start = len(site.log)
                out = m.one(site, folder, host, "both", not t)
                need(
                    out["row"]
                    == (rows[t]["published"] if t or host == "blog" else None)
                )
                trace[host] = {
                    "links": out["links"],
                    "requests": [[p, status] for p, status, _ in site.log[start:]],
                }
            result["runs"].append(trace)
        result["tools"] = m.DIGESTS
        return result


def check(data):
    with tempfile.TemporaryDirectory() as tmp:
        app = Path(tmp) / "NowFeed.pyz"
        app.write_bytes(kit.app())
        expected = compare(app, "https://example.org/both/")
    rows, _, _, wanted = observed()
    expected["tools"] = m.DIGESTS
    expected["runs"] = []
    for t in wanted:
        path = "both/" + wire.link(rows[t]["published"], "both")
        entry = {"save": t}
        for k in m.HOSTS:
            links = [path] if t or k == "blog" else []
            entry[k] = {
                "links": links,
                "requests": [["/both/atom.xml", 200]]
                + [["/" + link, 200] for link in links],
            }
        expected["runs"].append(entry)
    need(expected == data)
    return {k: v for k, v in data.items() if k not in ("runs", "tools")} | {
        "reader_runs": len(wanted) * len(m.HOSTS)
    }


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--live"]))
    print(json.dumps(check(live() if sys.argv[1:] else json.loads(DATA.read_bytes()))))

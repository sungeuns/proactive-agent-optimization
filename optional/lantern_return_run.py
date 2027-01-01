"""One local authorisation, multiple WooCommerce product edits and guest reads."""

import shutil
from dataclasses import asdict
from http.client import HTTPResponse
from unittest.mock import patch

from tools import lantern_return_plugin as plugin

from . import lantern_board_digest_run as e
from .lantern_board_digest_run import d, lab, millis, require, run, shop

PLAN = "research/lantern-return-plan.ko.md"
PHP = "optional/lantern_return.php"
MARKER = "<p>공개 쿠폰 목록은 지정된 페이지 API에서 확인하세요.</p>\n"
LANES = ("stale", "fresh", "live", "plain")


def sources():
    return e.sources() | {
        f: e.sha(f)
        for f in (
            PHP,
            PLAN,
            "optional/lantern_return_run.py",
            "tools/lantern_return_plugin.py",
            "woocommerce/offerwatch-return/offerwatch-return.php",
            "woocommerce/offerwatch-return/readme.txt",
        )
    }


def router(dest, source):
    path = e.router(dest, source)
    plugin.install(dest)
    shutil.copyfile(
        lab.ROOT / PHP, dest / "wordpress/wp-content/mu-plugins/lantern_return.php"
    )
    return path


def control(ask, client, op, **kwargs):
    ask("versions", trial_return={"op": op, **kwargs})
    return shop.store.read(client.metrics.with_name("return-log.json"))


def read(client, source):
    headers = []
    original = HTTPResponse.getheaders

    def capture(response):
        result = original(response)
        headers.append(response.getheader("Cache-Control"))
        return result

    with patch.object(HTTPResponse, "getheaders", capture):
        log = e.fetch(client, source, "page")
    (log["cache"],) = headers
    return log


def content(log):
    return log["data"]["content"]["rendered"]


def cases():
    for n in (1, 10, 100, 151):
        for k, first in (
            ("add", True),
            ("remove", False),
            ("existing", True),
            ("add", False),
        ):
            yield n, k, first


def compare(watch, before, after, at, lane):
    marked = lane != "plain"
    if not marked:
        before = e.base.forms(before)[False]
        after = e.base.forms(after)[False]
    return d.change(watch, before, after, at, marked=marked, permitted=True)


def trial(ask, client, ids, pages, displays, background, n, kind, live_first):
    static, live = pages
    initial = e.fetch(client, static, "item")
    watch = e.base.watch_for(initial["data"], initial["start"], {"kind": kind})
    grant = {"start": watch.start, "until": watch.until, "zone": "KR"}
    bg = {"rows": background["rows"][: n - 1]}
    pair = [ids[0], ids[220]]
    previous = e.post(
        ask, client, lists=[pair if kind == "existing" else pair[:1]], denied=False
    )
    row = previous["rows"][0]
    code, end = row["code"], row["end"]
    approved = control(
        ask, client, "approve", codes=[r["code"] for r in bg["rows"]] + [code]
    )
    before = e.body(ids, bg, previous, n)
    stage = e.post(ask, client, html=before)
    enrolled = {
        k: read(client, s) for k, s in zip(("static", "live"), pages, strict=True)
    }
    require(
        content(enrolled["live"]) == before
        and content(enrolled["static"]) == before + "\n",
        "Enrollment mismatch",
    )
    reference = lab.quote(client, code, grant, end)
    require(
        reference["total"] == (lab.TARGET if kind == "existing" else None),
        "Initial eligibility",
    )
    addition = (
        e.post(ask, client, lists=[pair], denied=False, prior=code)
        if kind != "existing"
        else None
    )
    middle = removal = None
    if kind == "remove":
        middle = e.post(ask, client, html=e.body(ids, bg, addition, n))
        removal = e.post(ask, client, lists=[pair[:1]], denied=False, prior=code)
    after = e.body(ids, bg, removal or addition or previous, n)
    truth = lab.quote(client, code, grant, end)
    require(
        truth["total"] == (None if kind == "remove" else lab.TARGET),
        "Final eligibility",
    )
    observed = {"stale": read(client, static)}
    publication = e.post(ask, client, html=after)
    for k in ("live", "fresh") if live_first else ("fresh", "live"):
        observed[k] = read(client, live if k == "live" else static)
    require(
        content(observed["live"]) == after
        and content(observed["fresh"]) == after + "\n",
        "Final mismatch",
    )
    lanes = {}
    for k in LANES:
        at = millis()
        use_live = k in ("live", "plain")
        old = content(enrolled["live" if use_live else "static"])
        new = content(observed["live" if use_live else k])
        lanes[k] = {"at": at, "choice": compare(watch, old, new, at, k), "send": None}
    quote, trace = e.prior.display(*displays, lanes, client, grant)
    if any(trace.values()):
        gold = run.calibrate(*displays, code)
    for k, lane in lanes.items():
        if trace[k]:
            lane["first"], lane["ms"] = run.longest(trace[k], gold[k], end * 1000)
            lane["different"] = any(
                px not in (gold[k], displays[1][k]) for _, px in trace[k]
            )
        else:
            lane.update(first=None, ms=0, different=False)
    return {
        "n": n,
        "kind": kind,
        "live_first": live_first,
        "initial": initial,
        "previous": previous,
        "approved": approved,
        "stage": stage,
        "enrolled": enrolled,
        "reference": reference,
        "addition": addition,
        "middle": middle,
        "removal": removal,
        "publication": publication,
        "truth": truth,
        "observed": observed,
        "lanes": lanes,
        "quote": quote,
    }


PROBES = (
    ("withdraw", "approve"),
    ("expired", "approve"),
    ("wrong-end", "approve"),
    ("wrong-sku", "approve"),
    ("missing", "approve"),
    ("hidden", "visible"),
    ("email", "clear-email"),
    ("amount", "reset-amount"),
    ("private", "published"),
    ("mixed", "valid"),
    ("repeat", "valid"),
    ("malformed", "valid"),
    ("empty", "valid"),
    ("collision", "unique"),
    ("off", "approve"),
)


def probes(ask, client, live, copy, background, ids):
    rows = background["rows"]
    codes = [r["code"] for r in rows]
    expected = e.body(ids, background, None, 1)
    require(rows[0]["members"] == [ids[0]], "Unexpected first row")

    def adjust(key):
        if key == "approve":
            return control(ask, client, key, codes=codes)
        return control(ask, client, "probe", case=key)

    log = []
    for name in ("approve", "copy", *(k for pair in PROBES for k in pair)):
        op = None if name == "copy" else adjust(name)
        result = read(client, copy if name == "copy" else live)
        good = name in {pair[1] for pair in PROBES}
        require(
            content(result) == (expected if good else MARKER),
            f"Unexpected result for {name}",
        )
        log.append({"name": name, "op": op, "read": result})
    return log


def measure():
    hashes = sources()
    lens = e.sizes()
    rows = []
    with (
        patch.object(shop, "router", router),
        shop.shop() as (ask, versions, client, setup),
        patch.object(run, "MODES", LANES),
        run.desktops() as displays,
    ):
        ids = setup["ids"]
        static = shop.clear(ask, client)
        install = control(ask, client, "setup")
        live, copy = [d.b.Page(**page) for page in install["pages"]]
        off = read(client, live)
        require(content(off) == MARKER, "Public before policy")
        background = e.post(ask, client, lists=e.allocation(ids, lens), denied=False)
        print("ready", flush=True)
        for case in cases():
            row = trial(ask, client, ids, (static, live), displays, background, *case)
            rows.append(row)
            print(
                *case,
                [row["observed"][k]["us"] for k in ("fresh", "live")],
                [k for k, v in row["lanes"].items() if v["ms"] >= 500],
                flush=True,
            )
        checks = probes(ask, client, live, copy, background, ids)
        require(hashes == sources(), "Source drift")
        return {
            "writer": "return",
            "setup": setup,
            "versions": versions,
            "sources": hashes,
            "source": asdict(static),
            "install": install,
            "off": off,
            "background": background,
            "requests": client.count,
            "orders": ask("orders")["count"],
            "rows": rows,
            "probes": checks,
        }


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())

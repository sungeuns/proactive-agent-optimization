"""Paired Woo Store API product discovery without any incoming webhooks."""

import argparse
import hashlib
import html
import json
import re
import shutil
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

from tools import evening_refresh as refresh
from tools.sale_times import require

from . import pulse_sql, url_woo
from .woo import runtime

REPORT = runtime.ROOT / "results/bouquet-woo.json"
ROOT = "/wp-json/wc/store/v1/products"
IDS = list(range(10, 110))
SIZES = (1, 10, 50, 100)
PREFIX = "id,sku,on_sale,prices"
API = PREFIX + ",extensions.offerwatch-evening"
NEXT = PREFIX + ",extensions.offerwatch-next"
HTML = PREFIX + ",price_html"
PLUGINS = [
    "offerwatch-window",
    "offerwatch-evening",
    "offerwatch-evening-public",
    "offerwatch-next",
]
ENTRY = """
if ($role==='bouquet_woo') {
    define('OFFERWATCH_WINDOW',array_combine(range(10,110),array_map(static fn($id)=>'bq-'.$id,range(10,110))));
    define('OFFERWATCH_EVENING',range(10,110));
    define('BOUQUET_POST_META',($input['fast']??false)===true);
    if (!($input['next_off']??false)) define('OFFERWATCH_NEXT',range(10,109));
    if (!($input['off']??false)) define('OFFERWATCH_EVENING_PUBLIC',range(10,109));
}
"""
ROLE = """
if ($role==='bouquet_woo') {$ow_boot_sql=$wpdb->num_queries;require __DIR__.'/../bouquet_woo.php';exit(1);}
if ($role==='url_woo') {require __DIR__.'/../url_woo.php';ow_reply(uw_run($input));}
"""


@contextmanager
def shop(*, probe=False):
    base = runtime.HERE
    source = (base / "bootstrap.php").read_text()
    for marker, body in [
        ("if ($role==='store_return')", ROLE),
        (
            "$_SERVER['REMOTE_ADDR']='127.0.0.1';",
            url_woo.ENTRY.replace("$role==='url_woo'", "$role==='bouquet_woo'") + ENTRY,
        ),
        ("    echo json_encode($data,", pulse_sql.CAPTURE),
    ]:
        require(source.count(marker) == 1)
        source = source.replace(marker, body + marker)
    source = source.replace("__DIR__", "'" + str(base).replace("'", "\\'") + "'")
    unpack = runtime.unpack

    def install(dest):
        unpack(dest)
        for slug in PLUGINS:
            folder = dest / "wordpress/wp-content/plugins" / slug
            folder.mkdir()
            source_file = runtime.ROOT / "woocommerce" / slug / (slug + ".php")
            dest_file = folder / (slug + ".php")
            shutil.copyfile(source_file, dest_file)
            if probe and slug == "offerwatch-next":
                # Replace only the read of already published post metadata in the
                # temporary plugin copy. Writes and the grant checks are unchanged.
                text = source_file.read_text()
                old = "$old = $p->get_meta( META, true, 'edit' );"
                new = "$old = BOUQUET_POST_META ? get_post_meta( $p->get_id(), META, true ) : $p->get_meta( META, true, 'edit' );"
                require(text.count(old) == 1)
                dest_file.write_text(text.replace(old, new))

    with (
        tempfile.TemporaryDirectory(dir="/tmp") as tmp,
        patch.object(runtime, "HERE", Path(tmp)),
        patch.object(runtime, "unpack", install),
    ):
        (Path(tmp) / "bootstrap.php").write_text(source)
        with runtime.store(zone="Asia/Seoul", bytecode=True) as ask:
            items = [{"sku": f"BQ-{i:03}", "price": 111000 + i} for i in range(10, 111)]
            ids = ask("seed", items=items, cost=2500, threshold=250000)["ids"]
            require([ids[x["sku"]] for x in items] == IDS + [110])
            ask("url_woo", op="style", style="normal")
            ask("url_woo", op="index", ids={x["sku"]: ids[x["sku"]] for x in items})
            ask("bouquet_woo", op="activate")
            yield ask


def path(ids, fields=API, **extra):
    if type(ids) is int:
        route = ROOT + "/" + str(ids)
        opts = {}
    else:
        route = ROOT
        opts = {"include": ",".join(map(str, ids)), "per_page": len(ids)}
    opts.update(_fields=fields, **extra)
    return (
        route
        + "?"
        + urlencode({k: v for k, v in opts.items() if v is not None}, safe=",")
    )


def get(ask, ids, fields=API, mode="both", fast=False, **extra):
    uri = path(ids, fields, **extra)
    left = time.time_ns() // 1000000
    start = time.perf_counter_ns()
    res = ask(
        "bouquet_woo",
        op="get",
        uri=uri,
        fast=fast,
        off=mode not in ("evening", "both"),
        next_off=mode not in ("next", "both"),
    )
    res.update(
        wall_us=(time.perf_counter_ns() - start) // 1000,
        left=left,
        right=time.time_ns() // 1000000,
        url_bytes=len(uri),
    )
    raw = res.pop("body")
    require(res["bytes"] == len(raw.encode()))
    return res, json.loads(raw)


ALL = PREFIX + ",extensions"
RETIMED = [10, 11, 14, 17, 30, 35, 70, 89, 108, 109]
DATA = re.compile(r'<data class="offerwatch-next" hidden value="([^"<>]+)"></data>')


def project(row):
    """Keep only public fields, check the exact serialized values before reducing."""
    uid = row["id"]
    p = row.get("prices", {})
    require(p.get("currency_code") == "KRW" and p.get("currency_minor_unit") == 0)
    out = {k: row[k] for k in ("id", "sku", "on_sale")}
    out.update({k: p[k] for k in ("price", "sale_price", "regular_price")})
    if "price_html" in row:
        text = row["price_html"]
        nx = DATA.findall(text)
        require(len(nx) == text.count("offerwatch-next") <= 1)
        if nx:
            out["next"] = json.loads(html.unescape(nx[0]))
        evidence = refresh.from_html(text)
        if evidence:
            out["evening"] = evidence
    else:
        for key, val in (row.get("extensions") or {}).items():
            if key.startswith("offerwatch-") and val:
                out[key[11:]] = val
    require(type(uid) is int)
    return out


def measure():
    records = []
    report = {
        "records": records,
        "changes": [],
        "shapes": {},
        "plugins": {
            slug: hashlib.sha256(
                (runtime.ROOT / "woocommerce" / slug / (slug + ".php")).read_bytes()
            ).hexdigest()
            for slug in PLUGINS
        },
    }
    with shop() as ask:
        report["versions"] = ask("versions")

        def mutate(action, ids):
            res = ask("bouquet_woo", op="change", ids=ids, action=action)
            require(res["saved"] == ids)
            report["changes"].append(dict(action=action, **res))

        def sample(name, ids, fields=NEXT, mode="next", **extra):
            r, body = get(ask, ids, fields, mode, **extra)
            r.update(name=name, mode=mode, uri=path(ids, fields, **extra))
            if r["status"] == 200:
                entries = body if type(body) is list else [body]
                r["rows"] = [project(x) for x in entries]
                if entries:
                    row = entries[0]
                    shape = {
                        "keys": sorted(row),
                        "prices": sorted(row["prices"]),
                        "extensions": sorted(row.get("extensions") or {}),
                    }
                    key = json.dumps(shape, sort_keys=True)
                    if key not in report["shapes"]:
                        report["shapes"][key] = len(report["shapes"])
                    r["shape"] = report["shapes"][key]
            else:
                r["error"] = body.get("code")
            records.append(r)
            return r

        mutate("open", [10, 110])
        time.sleep(1.1)
        report["signup"] = sample("signup", IDS, ALL, "both")["right"]
        time.sleep(1.1)
        mutate("open", IDS[1:])
        for i, wave in enumerate(("open", "retime")):
            if i:
                mutate("retime", RETIMED)
            for ty, fields, mode in (
                [("next", NEXT, "next"), ("time", HTML, "evening")]
                if not i
                else [("evening", API, "evening"), ("next", NEXT, "next")]
            ):
                name = wave + "-" + ty
                print("measuring", name, flush=True)
                for group in ["list", "detail"] if not i else ["detail", "list"]:
                    if group == "list":
                        for n in SIZES:
                            sample(name + "-list", IDS[:n], fields, mode)
                    else:
                        for uid in IDS:
                            sample(name + "-detail", uid, fields, mode)
            sample(wave + "-both", IDS, ALL, "both")
        for kind, fields in [
            ("next", NEXT),
            ("evening", API),
            ("time", HTML),
            ("end", API + ".end"),
            ("all", ALL),
            (
                "prices",
                "id,sku,on_sale,prices.price,prices.sale_price,prices.regular_price,prices.currency_code,prices.currency_minor_unit,extensions.offerwatch-next",
            ),
            ("full", None),
        ]:
            sample("fields-" + kind, [10, 11], fields, "both")
            sample("fields-" + kind + "-detail", 10, fields, "both")
        for n in SIZES:
            for config in (
                "off",
                "next",
                "evening",
                "both",
                "both",
                "evening",
                "next",
                "off",
            ):
                sample("cost", IDS[:n], ALL, config)
        sample("default", IDS, per_page=None)
        sample("too-many", IDS + [110])
        sample("page1", IDS + [110], per_page=100)
        sample("page2", IDS + [110], per_page=100, page=2)
        sample("ordered", [13, 10, 19, 14], orderby="include")
        sample("duplicate", [13, 10, 10, 99999, 14])
        sample("absent", 99999)
        sample("before-rewrite", IDS, ALL, "both")
        mutate("move", [10])
        mutate("clear", [11, 12])
        mutate("open", [11])
        mutate("future", [13])
        mutate("empty", [14])
        mutate("draft", [15])
        mutate("hidden", [16])
        mutate("sku", [17])
        sample("after-rewrite", IDS, ALL, "both")
        sample("after-rewrite-time", IDS, HTML, "both")
        sample("after-sale-filter", IDS, ALL, "both", on_sale="true")
        sample("after-unapproved", [110], ALL, "both")
        for uid in range(10, 18):
            sample("after-detail", uid, ALL, "both")
    report["shapes"] = [json.loads(key) for key in report["shapes"]]
    return report


def find(data, name):
    return [r for r in data["records"] if r["name"] == name]


def one(data, name):
    (r,) = find(data, name)
    return r


def index(entries):
    result = {x["id"]: x for x in entries}
    require(len(result) == len(entries))
    return result


def identity(row, mode):
    return {k: v for k, v in row[mode].items() if k != "read"}


def active(row, r, mode):
    uid = row["id"]
    require(type(uid) is int and row["sku"] == f"BQ-{uid:03}")
    require(
        row["on_sale"] is True and row["price"] == row["sale_price"] == str(97000 + uid)
    )
    require(row["regular_price"] == str(111000 + uid))
    m = row[mode]
    timekey = "regular_at" if mode == "next" else "start"
    fields = {timekey, "instance", "end", "read"}
    if mode == "next":
        fields |= {"product", "sku", "unit"}
        require(
            [m[k] for k in ("product", "sku", "unit")] == [uid, row["sku"], 97000 + uid]
        )
    require(set(m) == fields and refresh.e.k.UUID.fullmatch(m["instance"]))
    require(
        m[timekey] <= m["read"] < m["end"]
        and r["left"] // 1000 <= m["read"] <= r["right"] // 1000 < m["end"]
    )
    return identity(row, mode)


def costs(group):
    return dict(
        calls=len(group),
        body=sum(x["bytes"] for x in group),
        path=sum(x["url_bytes"] for x in group),
        wall_us=sum(x["wall_us"] for x in group),
        server_us=sum(x["server_us"] for x in group),
        **{
            name: sum(x["sql"][name] for x in group)
            for name in ("boot", "action", "shutdown", "total")
        },
    )


def pairs(data):
    summary = {}
    for wave, mode in [
        ("open", "next"),
        ("open", "time"),
        ("retime", "evening"),
        ("retime", "next"),
    ]:
        key = wave + "-" + mode
        rows = summary[key] = {}
        singles = find(data, key + "-detail")
        lists = find(data, key + "-list")
        require(len(singles) == 100 and len(lists) == len(SIZES))
        config = "next" if mode == "next" else "evening"
        fields = {"next": NEXT, "time": HTML, "evening": API}[mode]
        joint = index(one(data, wave + "-both")["rows"])
        for n, batch in zip(SIZES, lists):
            ids = IDS[:n]
            require(
                path(ids, fields) == batch["uri"]
                and batch["mode"] == config
                and batch["status"] == 200
            )
            items = index(batch["rows"])
            require(sorted(items) == ids)
            for uid, d in zip(ids, singles):
                (x,) = d["rows"]
                require(
                    path(uid, fields) == d["uri"]
                    and d["mode"] == config
                    and d["status"] == 200
                    and uid == x["id"]
                )
                require(
                    active(x, d, config)
                    == active(items[uid], batch, config)
                    == identity(joint[uid], config)
                )
            rows[str(n)] = {
                "list": costs([batch]),
                "detail": costs(singles[:n]),
                "wrong_by_position": sum(
                    x["id"] != uid for x, uid in zip(batch["rows"], ids)
                ),
            }
    return summary


def probe_meta():
    """One isolated data-access substitution. No change to the shipped product."""
    result = []
    with shop(probe=True) as ask:

        def save(action, ids):
            require(
                ask("bouquet_woo", op="change", ids=ids, action=action)["saved"] == ids
            )

        def capture(name, n):
            for fast in (False, True, True, False):
                r, rows = get(ask, IDS[:n], ALL, "next", fast)
                result.append(
                    dict(name=name, n=n, fast=fast, rows=list(map(project, rows)), **r)
                )

        save("open", IDS)
        for n in SIZES:
            capture("open", n)
        save("retime", RETIMED)
        save("empty", [12])
        save("clear", [13, 14])
        save("open", [14])
        save("hidden", [15])
        save("move", [10])
        save("sku", [16])
        capture("changed", 100)
    return result


def normalized(r):
    """Ignore only the response-specific second, checked separately, not price or identity."""
    return {
        x["id"]: {
            k: identity(x, k) if k in ("next", "evening") else v for k, v in x.items()
        }
        for x in r["rows"]
    }


def verify(data):
    require(data["versions"]["woocommerce"] == "11.4.1")
    require(len(data["records"]) == 485 and len(data["probe"]) == 20)
    for r in data["records"] + data["probe"]:
        sql = r["sql"]
        require(sql["total"] == sql["boot"] + sql["action"] + sql["shutdown"])
        require(
            0 < r["server_us"] <= r["wall_us"]
            and r["bytes"] > 0
            and r["left"] <= r["right"]
        )
        if "uri" in r:
            require(len(r["uri"]) == r["url_bytes"] and r["uri"].startswith(ROOT))
        if r["status"] != 200:
            require(
                r["name"] in ("too-many", "after-detail", "absent")
                and r["status"] in (400, 404)
            )
            continue
        index(r["rows"])
        for row in r["rows"]:
            for mode in ("next", "evening"):
                if mode in row:
                    if mode == "evening" and row["sku"] == "BQ-REPLACED":
                        require(row["id"] == 17)
                        continue
                    active(row, r, mode)
    summary = pairs(data)
    first = index(one(data, "signup")["rows"])
    require(sorted(first) == IDS and [i for i in IDS if first[i]["on_sale"]] == [10])
    require(data["signup"] == one(data, "signup")["right"])
    opened = index(one(data, "open-both")["rows"])
    retimed = index(one(data, "retime-both")["rows"])
    require(identity(first[10], "next") == identity(opened[10], "next"))
    for i in IDS:
        for mode in ("evening", "next"):
            expected = identity(opened[i], mode)
            if i in RETIMED:
                expected["end"] += 300 if i % 2 else -300
            require(expected == identity(retimed[i], mode))
    after = one(data, "after-rewrite")
    changed = index(after["rows"])
    require(normalized(after) == normalized(one(data, "after-rewrite-time")))
    require(set(IDS) - set(changed) == {15})
    require(not changed[12]["on_sale"] and not changed[13]["on_sale"])
    require(changed[17]["sku"] == "BQ-REPLACED")
    for i in (14, 16, 17):
        require(changed[i]["on_sale"] and "next" not in changed[i])
    require(identity(retimed[10], "next") == identity(changed[10], "next"))
    require(retimed[10]["evening"]["instance"] != changed[10]["evening"]["instance"])
    require(retimed[11]["next"]["instance"] != changed[11]["next"]["instance"])
    require(
        set(index(one(data, "after-sale-filter")["rows"])) == set(changed) - {12, 13}
    )
    require("next" not in one(data, "after-unapproved")["rows"][0])
    require(
        len(one(data, "default")["rows"]) == 10
        and one(data, "too-many")["status"] == 400
    )
    require(
        sorted(index(one(data, "page1")["rows"] + one(data, "page2")["rows"]))
        == IDS + [110]
    )
    require(list(index(one(data, "ordered")["rows"])) == [13, 10, 19, 14])
    require(sorted(index(one(data, "duplicate")["rows"])) == [10, 13, 14])
    for suffix in ("", "-detail"):
        expected = one(data, "fields-all" + suffix)
        for key in ("end", "next", "evening", "prices"):
            value = one(data, "fields-" + key + suffix)
            require(
                value["shape"] == expected["shape"]
                and value["bytes"] == expected["bytes"]
            )
            require(normalized(value) == normalized(expected))
    for j, n in enumerate((*SIZES, 100)):
        samples = data["probe"][j * 4 : j * 4 + 4]
        require([v["fast"] for v in samples] == [False, True, True, False])
        for r in samples:
            require(n == r["n"] == len(r["rows"]) and r["bytes"] == samples[0]["bytes"])
            require(normalized(r) == normalized(samples[0]))
    return {
        "pairs": summary,
        "post_signup": len(IDS) - 1,
        "strict": sum(
            x["next"]["regular_at"] * 1000 > data["signup"] + 1000
            for x in opened.values()
        ),
        "sql100": {
            mode: [
                v["sql"]["total"]
                for v in find(data, "cost")
                if v["mode"] == mode and len(v["rows"]) == 100
            ]
            for mode in ["off", "next", "evening", "both"]
        },
        "probe_sql": [v["sql"]["total"] for v in data["probe"] if v["n"] == 100],
    }


def load():
    return json.loads(REPORT.read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--measure",
        action="store_true",
        help="replace the local observations with two new disposable stores",
    )
    args = parser.parse_args()
    if args.measure:
        data = measure()
        data["probe"] = probe_meta()
        summary = verify(data)
        REPORT.write_text(
            json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
        )
    else:
        summary = verify(load())
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()

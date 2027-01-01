"""Verify only the separately opted-in guest read surfaces against a real Woo sale."""

import argparse
import hashlib
import json
import re
import shutil
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from unittest.mock import patch

from tools.sale_times import require

from . import evening_woo as base

PUBLIC = base.fixture.WC / "offerwatch-evening-public/offerwatch-evening-public.php"
REPORT = base.REPORT.with_name("evening-woo-public.json")
EXTRA = r"""
if ($role==='retime_woo') {
    if ($input['config']!=='off') define('OFFERWATCH_EVENING_PUBLIC',$input['config']==='public_other'?[10]:[11]);
    if ($input['config']==='admin_page') define('WP_ADMIN',true);
    if ($input['config']==='no_evening') {
        $GLOBALS['wp_filter']['option_active_plugins'][10][]=['function'=>static function($paths) {
            return array_values(array_diff($paths,['offerwatch-evening/offerwatch-evening.php']));
        },'accepted_args'=>1];
    }
}
"""
READ = r"""
if ($path==='probe') {
    $extract=static function($html) {
        preg_match_all('~<time class="offerwatch-evening"[^>]*>[^<]*</time>~',$html,$match);
        if (count($match[0])!==substr_count($html,'offerwatch-evening')) exit(1);
        return $match[0];
    };
    if ($input['config']==='closed') update_option('woocommerce_coming_soon','yes');
    if ($input['config']==='password') wp_update_post(['ID'=>11,'post_password'=>wp_generate_password(12,false)]);
    $direct=$p->get_price_html();
    $public_on=defined('OFFERWATCH_EVENING_PUBLIC') && in_array(11,OFFERWATCH_EVENING_PUBLIC,true);
    $registered=function_exists('OfferWatch\\EveningPublic\\evidence');
    $product=$p;
    ob_start(null);
    wc_get_template('single-product/price.php');
    $theme=ob_get_clean();
    $result=['enabled'=>$public_on,'loaded'=>$registered,'direct'=>$extract($direct),'theme'=>$extract($theme),
             'admin'=>is_admin(),'product'=>null,'list'=>null];
    foreach (['product'=>'products/11','list'=>'products'] as $key=>$route) {
        $r=new WP_REST_Request('GET','/wc/store/v1/'.$route);
        if ($key==='list') $r->set_query_params(['include'=>[11],'per_page'=>1]);
        $response=rest_do_request($r);
        $rows=json_decode(wp_json_encode($response->get_data()),true,64,JSON_THROW_ON_ERROR);
        $status=$response->get_status();
        if ($key==='list') $rows=$rows[0]??[];
        if ($status!==200 || ($rows['id']??null)!==11) {
            $result[$key]=['status'=>$status,'absent'=>true];
            continue;
        }
        $result[$key]=['status'=>$status,'extension'=>$rows['extensions']['offerwatch-evening']??null,
            'price_marker'=>$extract($rows['price_html']??'')];
    }
    if ($input['config']==='closed') update_option('woocommerce_coming_soon','no');
    if ($input['config']==='password') wp_update_post(['ID'=>11,'post_password'=>'']);
} elseif ($path==='save') {
"""


@contextmanager
def store():
    runtime = base.fixture.native.runtime
    orig = runtime.unpack

    def install(dest):
        orig(dest)
        folder = dest / "wordpress/wp-content/plugins" / PUBLIC.parent.name
        folder.mkdir()
        shutil.copyfile(PUBLIC, folder / PUBLIC.name)

    code = base.ROLE
    # This add-on must populate the product extension. The original check still
    # requires the cart line to expose Window only.
    marker = "isset($product['extensions']['offerwatch-evening'])"
    require(code.count(marker) == 1)
    code = code.replace(marker, "!" + marker)
    old = "['offerwatch-window','offerwatch-evening'] as $slug"
    branch = "if ($path==='save') {"
    require(code.count(old) == code.count(branch) == 1)
    code = code.replace(
        old,
        "['offerwatch-window','offerwatch-evening','offerwatch-evening-public'] as $slug",
    ).replace(branch, READ)
    with (
        patch.object(runtime, "unpack", install),
        patch.object(base, "ROLE", code),
        patch.object(base, "BOOT", base.BOOT + EXTRA),
        base.store() as live,
    ):
        yield live


def measure():
    with store() as (run, ask, plugins):
        rows = {}

        def probe(key, config="both", actor="guest"):
            record = run(
                "probe", actor=actor, config=config, production=config == "production"
            )
            rows[key] = record
            print(
                key,
                len(record["result"]["theme"]),
                record["result"]["product"].get("extension"),
                flush=True,
            )

        def save(key, params):
            rows[key] = run("save", params)

        t = int(time.time())
        probe("regular")
        save("open", base.term(t - 20, t + 300))
        for config in (
            "off",
            "public_other",
            "other",
            "unlisted",
            "disabled",
            "bad",
            "no_evening",
            "absent",
            "production",
            "closed",
            "password",
            "admin_page",
            "both",
        ):
            probe(config, config)
        probe("manager", actor="manager")
        probe("admin", actor="admin")
        save("edit", {"date_on_sale_to": t + 400})
        probe("extended")
        rows["cart"] = run("cart", actor="guest")
        for key, bad, good in (
            ("stock_status", "outofstock", "instock"),
            ("catalog_visibility", "hidden", "visible"),
            ("status", "private", "publish"),
        ):
            save(key, {key: bad})
            probe(key + "_view")
            save(key + "_restore", {key: good})
        save("clear", base.term())
        probe("cancel")
        start = int(time.time()) + 4
        end = start + 6
        save("future", base.term(start, end))
        probe("planned")
        base.wait(start + 1.05)
        probe("lag")
        rows["job"] = run("job", {"edge": "start"}, actor="guest")
        probe("active")
        base.wait(end + 1.1)
        probe("expired")
        return {
            "version": ask("versions"),
            "orders": ask("orders")["count"],
            "plugins": plugins,
            "records": rows,
            "hashes": [
                hashlib.sha256(f.read_bytes()).hexdigest()
                for f in (base.WINDOW, base.PLUGIN, PUBLIC)
            ],
        }


def validate(row, fields):
    p = row["before"]
    require(
        type(fields) is dict and set(fields) == {"instance", "start", "end", "read"}
    )
    base.verify_uuid(fields["instance"])
    require(all(type(fields[k]) is int for k in ("start", "end", "read")))
    require(
        fields["instance"] == p["instance"]
        and fields["start"] == p["start"]
        and fields["end"] == p["end"]
    )
    require(
        fields["start"] <= row["began"] <= fields["read"] <= row["done"] < fields["end"]
    )


def markup(row, markers):
    require(len(markers) == 1)
    matched = re.fullmatch(
        r'<time ((?:[a-z-]+="[^"]*" ?)+)>([^<>]*)</time>', markers[0]
    )
    require(matched)
    pairs = re.findall(r'([a-z-]+)="([^"]*)"', matched[1])
    attr = dict(pairs)
    require(len(attr) == len(pairs) == 6 and attr["class"] == "offerwatch-evening")
    data = {
        "instance": attr["data-instance"],
        **{k: int(attr["data-" + k]) for k in ("start", "end", "read")},
    }
    validate(row, data)
    when = datetime.fromtimestamp(data["end"], UTC)
    require(attr["datetime"] == when.strftime("%Y-%m-%dT%H:%M:%SZ"))
    require(matched[2] == when.strftime("Sale ends %Y-%m-%d %H:%M:%S UTC"))


def grade(data):
    require(data["orders"] == 0 and data["version"]["woocommerce"] == "11.4.1")
    require(
        data["hashes"]
        == [
            hashlib.sha256(f.read_bytes()).hexdigest()
            for f in (base.WINDOW, base.PLUGIN, PUBLIC)
        ]
    )
    require(
        data["plugins"]["plugins"]
        == [
            f"{x}/{x}.php"
            for x in (
                "offerwatch-evening-public",
                "offerwatch-evening",
                "offerwatch-window",
                "woocommerce",
            )
        ]
    )
    rows = data["records"]
    shown = {"both", "extended", "active"}
    checks = {k for k, q in rows.items() if q["path"] == "probe"}
    require(len(checks) == 25 and shown <= checks)
    for key in checks:
        row = rows[key]
        result = row["result"]
        require(
            row["before"] == row["after"] and not row["signals"] and not row["marks"]
        )
        require(row["http"] == row["mail"] == 0 and result["loaded"])
        require(result["enabled"] == (key not in ("off", "public_other")))
        require(result["admin"] == (key == "admin_page"))
        require(row["actor"] == (key if key in ("admin", "manager") else "guest"))
        for name in ("direct", "theme"):
            if key in shown:
                markup(row, result[name])
            else:
                require(not result[name])
        for end in ("product", "list"):
            body = result[end]
            if key in shown:
                require(body["status"] == 200)
                validate(row, body["extension"])
                markup(row, body["price_marker"])
            else:
                require(
                    body.get("extension") in (None, []) and not body.get("price_marker")
                )
    base.verify_cart(rows["cart"], True)
    base.verify_signal(rows["open"], True)
    base.verify_signal(rows["edit"])
    require(
        rows["extended"]["before"] == rows["cart"]["before"] == rows["edit"]["after"]
    )
    require(rows["lag"]["before"]["stored"] == 111000)
    require(
        rows["job"]["result"]["status"] == "complete"
        and rows["active"]["before"]["stored"] == 97500
    )
    require(
        rows["planned"]["done"]
        < rows["active"]["before"]["start"]
        <= rows["lag"]["began"]
    )
    require(rows["lag"]["done"] <= rows["job"]["began"] <= rows["active"]["began"])
    require(rows["expired"]["began"] > rows["active"]["before"]["end"])
    return {"visible": len(shown), "silent": len(checks - shown), "matched_cart": 1}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        data = measure()
        grade(data)
        REPORT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    print(json.dumps(grade(json.loads(REPORT.read_bytes())), indent=2))

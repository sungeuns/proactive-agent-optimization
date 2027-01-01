"""Compare authorized end changes against live, anonymous Window cart evidence."""

import argparse
import hashlib
import json
import time
from contextlib import contextmanager
from unittest.mock import patch

from tools.sale_times import require

from . import retime_woo as fixture

REPORT = fixture.REPORT.with_name("evening-woo.json")
WINDOW = fixture.WC / "offerwatch-window/offerwatch-window.php"
PLUGIN = fixture.WC / "offerwatch-evening/offerwatch-evening.php"

# The disposable plugin installer takes its CLI role, plugin paths and boot code from the fixture.
BOOT = r"""
if ($role==='retime_woo') {
    $config=$input['config'];
    if ($config!=='disabled') define('OFFERWATCH_EVENING',$config==='unlisted'?[10]:[11]);
    define('OFFERWATCH_WINDOW',match($config){'other'=>[10=>'other'],'bad'=>[11=>'NOT VALID'],default=>[11=>'lead-b']});
    if ($input['path']==='box') define('WP_ADMIN',true);
    if (in_array($config,['baseline','absent'],true)) {
        $GLOBALS['wp_filter']['option_active_plugins'][10][]=['function'=>static function($paths) use ($config) {
            $off=$config==='baseline'?'offerwatch-evening':'offerwatch-window';
            return array_values(array_diff($paths,[$off.'/'.$off.'.php']));
        },'accepted_args'=>1];
    }
}
"""
ROLE = r"""
if ($role==='retime_woo') {
    require_once __DIR__.'/patch.php';
    require_once __DIR__.'/hooks.php';
    offerwatch_patch_guard();
    if (!WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()) exit(1);
    $path=$input['path'];
    if ($path==='rest') require_once __DIR__.'/store_return.php';
    if ($path==='activate') {
        require_once ABSPATH.'wp-admin/includes/plugin.php';
        $operator=get_user_by('login','local-operator');
        if (!$operator || !user_can($operator,'activate_plugins')) exit(1);
        wp_set_current_user($operator->ID);
        foreach (['offerwatch-window','offerwatch-evening'] as $slug) {
            $result=activate_plugin($slug.'/'.$slug.'.php');
            if (is_wp_error($result)) throw new RuntimeException($result->get_error_code());
        }
        ow_reply(['plugins'=>get_option('active_plugins')]);
    }
    $loaded=[function_exists('OfferWatch\\Window\\label'),function_exists('OfferWatch\\Evening\\enabled')];
    $scope=[($loaded[0] && OfferWatch\Window\label(11)!==null),
        defined('OFFERWATCH_EVENING') && in_array(11,OFFERWATCH_EVENING,true)];
    $actor=$input['actor'];
    if ($actor!=='guest') {
        $name=match($actor){'manager'=>'lead-manager','admin'=>'local-operator'};
        $u=get_user_by('login',$name);
        if (!$u) exit(1);
        wp_set_current_user($u->ID);
    }
    $raw=static function() {
        $field=static fn($k)=>get_post_meta(11,$k,true);
        return ['start'=>(int)$field('_sale_price_dates_from'),'end'=>(int)$field('_sale_price_dates_to'),
            'instance'=>$field('_offerwatch_window_instance')?:null,'sku'=>$field('_sku'),
            'stored'=>(int)$field('_price'),'sale'=>(int)$field('_sale_price'),
            'status'=>get_post(11)->post_status,'stock'=>$field('_stock_status'),
            'attribute'=>match($field('_evening_control')){''=>0,'editor'=>1,'second edit'=>2},
            'visibility'=>wc_get_product(11)->get_catalog_visibility('edit')];
    };
    $marks=[];$signals=[];$writes=0;$jobs=0;$via=0;$http=0;$mail=0;
    $source=static function() use (&$via) {
        foreach (debug_backtrace(DEBUG_BACKTRACE_IGNORE_ARGS) as $row) {
            if (basename($row['file']??'')==='offerwatch-evening.php') {
                $via++; break;
            }
        }
    };
    add_filter('query',static function($sql) use (&$writes,$source) {
        if (preg_match('/^\s*(INSERT|UPDATE|REPLACE|DELETE|CREATE|DROP|ALTER)\b/i',$sql)) {
            $writes++;
            $source();
        }
        return $sql;
    });
    add_action('action_scheduler_stored_action',static function() use (&$jobs,$source) { $jobs++;$source(); });
    add_filter('pre_http_request',static function($value) use (&$http) { $http++;return $value; },1);
    add_filter('pre_wp_mail',static function($value) use (&$mail) { $mail++;return $value; },1);
    foreach (['woocommerce_before_product_object_save','woocommerce_after_product_object_save'] as $h) {
        add_action($h,static function($p) use($h,&$marks) {
            if ($p->get_id()===11) $marks[]=['step'=>$h,'fields'=>array_keys($p->get_changes()),
                'end'=>(int)get_post_meta(11,'_sale_price_dates_to',true)];
        },80);
    }
    add_action('wc_offerwatch_evening',static function($notice) use (&$signals,&$marks) {
        if (array_keys($notice)!==['product','sku','instance','start','previous','end','read']) exit(1);
        $signals[]=$notice;
        $marks[]=['step'=>'notice','end'=>(int)get_post_meta(11,'_sale_price_dates_to',true)];
    });
    $p=wc_get_product(11);
    if (!$p || !$p->is_type('simple') || $p->get_regular_price()!=='111000') exit(1);
    $params=$input['params'];$guard=$input['guard']??'';
    if ($guard==='meta') $p->update_meta_data('_evening_control','editor');
    if ($guard==='modify') $p->update_meta_data('_evening_control','second edit');
    if ($guard==='delete') $p->delete_meta_data('_evening_control');
    if ($guard==='actor') add_action('woocommerce_after_product_object_save',static fn()=>wp_set_current_user(0),85);
    if ($guard==='race') add_action('woocommerce_before_product_object_save',static function($v) {
        if ($v->get_id()===11) $v->set_date_on_sale_to($v->get_date_on_sale_to('edit')->getTimestamp()+30);
    },95);
    $before=$raw();$began=time();$result=null;
    if ($path==='save') {
        if (is_wp_error($p->set_props($params))) exit(1);
        $p->save();
    } elseif ($path==='rest') {
        $result=sr_write($p,$params)['status'];
    } elseif ($path==='box') {
        $_POST=$params;
        WC_Meta_Box_Product_Data::save(11,get_post(11));
    } elseif ($path==='job') {
        if (get_current_user_id() || !in_array($params['edge'],['start','end'],true)) exit(1);
        [$code,$due]=ow_sale_job(11,$params['edge']);
        if ($due>time()) exit(1);
        ActionScheduler::runner()->process_action($code,'Local offline lab');
        $result=['due'=>$due,'status'=>ActionScheduler::store()->get_status($code)];
    } elseif ($path==='cart') {
        if (get_current_user_id()) exit(1);
        $token=bin2hex(random_bytes(16));
        $_SERVER['HTTP_X_OFFERWATCH_CHECK']=$token;
        $nonce=null;
        $fetch=static function(string $path,?array $body=null) use (&$nonce) {
            $r=new WP_REST_Request($body===null?'GET':'POST','/wc/store/v1/'.$path);
            if ($body!==null) {
                if (!$nonce) exit(1);
                $r->set_header('Nonce',$nonce);
                $r->set_header('Content-Type','application/json');
                $r->set_body(wp_json_encode($body));
            }
            $res=rest_do_request($r);
            $nonce=$res->get_headers()['Nonce']??null;
            $data=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
            if (!in_array($res->get_status(),[200,201],true) || !empty($data['errors'])) exit(1);
            return $data;
        };
        $product=$fetch('products/11');
        $empty=$fetch('cart');
        if (!empty($empty['items']) || !empty($empty['coupons']) || isset($product['extensions']['offerwatch-evening'])) exit(1);
        $address=['country'=>'KR','postcode'=>'04524','state'=>'','city'=>''];
        $fetch('cart/update-customer',['shipping_address'=>$address,'billing_address'=>$address]);
        $q=$fetch('cart/add-item',['id'=>11,'quantity'=>1]);
        $line=$q['items'][0];$totals=$q['totals'];
        if (count($q['items'])!==1 || $line['id']!==11 || $line['quantity']!==1 ||
            isset($line['extensions']['offerwatch-evening']) || !empty($q['coupons']) ||
            $totals['currency_code']!=='KRW' || $totals['currency_minor_unit']!==0 ||
            $totals['total_discount']!=='0' || $totals['total_fees']!=='0' || $totals['total_tax']!=='0') exit(1);
        $w=$line['extensions']['offerwatch-window']?:null;
        if ($w) {
            if ($w['check']!==$token) exit(1);
            unset($w['check']);
        }
        $result=['active'=>$product['on_sale'],'public'=>(int)$product['prices']['price'],
            'shown'=>(int)$line['prices']['price'],'line'=>(int)$line['totals']['line_total'],
            'shipping'=>(int)$totals['total_shipping'],'total'=>(int)$totals['total_price'],'window'=>$w];
    } else exit(1);
    $after=$raw();$done=time();
    $pending=[];
    foreach (['start','end'] as $edge) {
        $ids=as_get_scheduled_actions(['hook'=>"wc_product_{$edge}_scheduled_sale",
             'args'=>['product_id'=>11],'group'=>'woocommerce-sales',
             'status'=>ActionScheduler_Store::STATUS_PENDING,'per_page'=>2],'ids');
        $pending[$edge]=$ids?ow_sale_job(11,$edge)[1]:null;
    }
    if (did_action('woocommerce_webhook_delivery') || as_has_scheduled_action('woocommerce_deliver_webhook_async')) exit(1);
    ow_reply(compact('path','actor','loaded','scope','before','after','began','done','result',
                     'signals','marks','writes','jobs','via','http','mail','pending'));
}
"""


@contextmanager
def store():
    with (
        patch.object(fixture, "BOOT", BOOT),
        patch.object(fixture, "ROLE", ROLE),
        patch.object(fixture, "AGENDA", WINDOW),
        patch.object(fixture, "PLUGIN", PLUGIN),
        fixture.store() as (run, ask, active),
    ):
        require(ask("terms", cost=2500, threshold=200000)["fee"] == 2500)
        yield run, ask, active


def wait(unix):
    time.sleep(max(0, unix - time.time()))


def term(start=None, end=None):
    return {
        "sale_price": "97500" if start else "",
        "date_on_sale_from": start or "",
        "date_on_sale_to": end or "",
    }


def run_shop(direction):
    with store() as (run, ask, plugins):
        records = {}

        def add(key, path, params=None, **kwargs):
            require(key not in records)
            actor = kwargs.pop(
                "actor", "guest" if path in ("job", "cart") else "manager"
            )
            row = run(path, params, actor=actor, **kwargs)
            records[key] = row
            print(
                key,
                len(row["signals"]),
                row["after"]["stored"],
                row["result"]["line"] if path == "cart" else "-",
                flush=True,
            )

        t = int(time.time())
        old = t - 20
        e = t + 600
        add("initial", "cart")
        add("open", "save", term(old, e))
        add("opening_cart", "cart")
        add("same", "save", term(old, e))
        add("longer", "save", term(old, e + 120))
        add("extension_cart", "cart")
        add("shorter", "rest", fixture.rest(old, e - 60), actor="admin")
        add("shorter_cart", "cart")
        add("description", "save", {"description": "editor note"})
        add("amount_and_end", "rest", fixture.rest(old, e) | {"sale_price": "97501"})
        add("price_restore", "save", {"sale_price": "97500"})
        add(
            "note_and_end",
            "save",
            {"date_on_sale_to": e + 110, "description": "second note"},
        )
        add("meta_and_end", "save", {"date_on_sale_to": e + 120}, guard="meta")
        add("modify_meta", "save", {"date_on_sale_to": e + 121}, guard="modify")
        add("delete_meta", "save", {"date_on_sale_to": e + 122}, guard="delete")
        add("changed_start", "save", term(old + 5, e + 125))
        add("shift_again", "save", term(old, e + 130))
        add("cancel", "rest", fixture.rest(None, None))
        add("cancel_cart", "cart")
        add("reopen", "rest", fixture.rest(old, e), actor="admin")
        add("reopen_cart", "cart")
        add("guest_denied", "rest", fixture.rest(old, e + 90), actor="guest")
        for i, config in enumerate(
            (
                "unlisted",
                "disabled",
                "other",
                "bad",
                "absent",
                "guest_save",
                "production",
                "actor",
                "race",
            )[::direction]
        ):
            add(
                config,
                "save",
                {"date_on_sale_to": e + 60 + i * 10},
                actor="guest" if config == "guest_save" else "manager",
                config=config,
                production=config == "production",
                guard=config,
            )
        for i, (field, bad, good) in enumerate(
            (
                ("sku", "LEAD-ALT", "LEAD-B"),
                ("stock_status", "outofstock", "instock"),
                ("status", "private", "publish"),
                ("catalog_visibility", "hidden", "visible"),
            )[::direction]
        ):
            add(field, "save", {field: bad, "date_on_sale_to": e + 250 + 20 * i})
            add(
                field + "_back",
                "save",
                {field: good, "date_on_sale_to": e + 260 + 20 * i},
            )
        for config in ("both", "baseline")[::direction]:
            add(
                "prepare_" + config,
                "save",
                {"date_on_sale_to": e + 400},
                config="baseline",
            )
            add("paired_" + config, "save", {"date_on_sale_to": e + 500}, config=config)
        add("clear", "save", term())
        day = fixture.datetime.now(fixture.ZoneInfo("Asia/Seoul")).date()
        add("admin_open", "box", fixture.box(day, day + fixture.timedelta(days=1)))
        add("admin_extend", "box", fixture.box(day, day + fixture.timedelta(days=2)))
        add("admin_cart", "cart")
        add("empty", "save", term())
        start = int(time.time()) + 4
        finish = start + 9
        add("plan", "rest", fixture.rest(start, finish))
        add("pre_start", "cart")
        wait(start + 1.05)
        add("effective", "cart")
        if direction == 1:
            wait(start + 2.05)
            add("job_start", "job", {"edge": "start"})
        wait(start + 3.05)
        add("manual_extension", "save", term(start, finish + 2))
        add("manual_cart", "cart")
        add("further_change", "save", term(start, finish + 3))
        add("further_cart", "cart")
        wait(finish + 4.1)
        add("expired", "cart")
        add("job_end", "job", {"edge": "end"})
        add("after_end", "cart")
        return {
            "version": ask("versions"),
            "orders": ask("orders")["count"],
            "plugins": plugins,
            "records": records,
        }


def measure():
    return {
        "window": hashlib.sha256(WINDOW.read_bytes()).hexdigest(),
        "plugin": hashlib.sha256(PLUGIN.read_bytes()).hexdigest(),
        "shops": [run_shop(i) for i in (1, -1)],
    }


OPEN = {"open", "reopen", "admin_open"}
EDIT = {"longer", "shorter", "paired_both", "admin_extend", "further_change"}
CARTS = {
    "initial",
    "opening_cart",
    "extension_cart",
    "shorter_cart",
    "cancel_cart",
    "reopen_cart",
    "admin_cart",
    "pre_start",
    "effective",
    "manual_cart",
    "further_cart",
    "expired",
    "after_end",
}


def verify_uuid(value):
    from uuid import UUID

    ref = UUID(value)
    require(ref.version == 4 and str(ref) == value)


def verify_signal(row, first=False):
    a, b = row["before"], row["after"]
    require(
        row["actor"] in ("manager", "admin") and row["path"] in ("save", "rest", "box")
    )
    require(row["scope"] == [True, True] and row["loaded"] == [True, True])
    require(a["sku"] == b["sku"] == "LEAD-B" and b["stored"] == b["sale"] == 97500)
    for state in (a, b):
        require(
            state["stock"] == "instock"
            and state["status"] == "publish"
            and state["visibility"] == "visible"
        )
    if first:
        require(
            a["start"] == a["end"] == a["sale"] == 0
            and a["instance"] is None
            and a["stored"] == 111000
        )
    else:
        require(
            a["start"] == b["start"]
            and a["end"] != b["end"]
            and a["instance"] == b["instance"]
        )
        require(
            a["sale"] == a["stored"] == b["sale"] and a["attribute"] == b["attribute"]
        )
    require(len(row["signals"]) == 1)
    msg = row["signals"][0]
    verify_uuid(msg["instance"])
    require(
        msg
        == {
            "product": 11,
            "sku": "LEAD-B",
            "instance": b["instance"],
            "start": b["start"],
            "previous": a["end"],
            "end": b["end"],
            "read": msg["read"],
        }
    )
    require(
        all(
            type(msg[k]) is int for k in ("product", "start", "previous", "end", "read")
        )
    )
    require(row["began"] <= msg["read"] <= row["done"])
    require(
        0 < msg["start"] <= msg["read"] < msg["end"]
        and (first or msg["read"] < msg["previous"])
    )
    marks = row["marks"]
    require(
        [m["step"] for m in marks]
        == [
            "woocommerce_before_product_object_save",
            "woocommerce_after_product_object_save",
            "notice",
        ]
    )
    require([m["end"] for m in marks] == [a["end"], b["end"], b["end"]])
    require("date_on_sale_to" in marks[0]["fields"])
    if not first:
        require(set(marks[0]["fields"]) <= {"date_on_sale_to", "date_on_sale_from"})


def verify_cart(row, live):
    require(
        row["actor"] == "guest" and row["before"] == row["after"] and row["marks"] == []
    )
    result = row["result"]
    current = 97500 if live else 111000
    require(
        result["active"] is live
        and result["public"] == result["shown"] == result["line"] == current
    )
    require(result["shipping"] == 2500 and result["total"] == current + 2500)
    w = result["window"]
    if live:
        a = row["before"]
        verify_uuid(a["instance"])
        require(
            w
            == {
                "instance": a["instance"],
                "from": a["start"],
                "until": a["end"],
                "campaign": "lead-b",
                "read": w["read"],
            }
        )
        require(a["start"] <= row["began"] <= w["read"] <= row["done"] < a["end"])
    else:
        require(w is None)


def grade(data):
    from collections import Counter

    require(data["window"] == hashlib.sha256(WINDOW.read_bytes()).hexdigest())
    require(data["plugin"] == hashlib.sha256(PLUGIN.read_bytes()).hexdigest())
    require(len(data["shops"]) == 2)
    count = Counter()
    for idx, shop in enumerate(data["shops"]):
        require(shop["version"]["woocommerce"] == "11.4.1" and shop["orders"] == 0)
        require(
            shop["plugins"]["plugins"]
            == [
                f"{k}/{k}.php"
                for k in ("offerwatch-evening", "offerwatch-window", "woocommerce")
            ]
        )
        rows = shop["records"]
        require(len(rows) == 59 - idx and ("job_start" in rows) == (idx == 0))
        expected = OPEN | EDIT | ({"manual_extension"} if not idx else set())
        require(expected <= set(rows))
        previous = None
        for key, row in rows.items():
            a, b = row["before"], row["after"]
            require(
                row["via"] == row["http"] == row["mail"] == 0
                and row["began"] <= row["done"]
            )
            if previous:
                require(previous["after"] == a and previous["done"] <= row["began"])
            previous = row
            require(
                row["loaded"]
                == [
                    key != "absent",
                    key not in ("prepare_baseline", "prepare_both", "paired_baseline"),
                ]
            )
            require(
                row["scope"]
                == [
                    key not in ("bad", "other", "absent", "production"),
                    key not in ("unlisted", "disabled"),
                ]
            )
            if key in expected:
                verify_signal(row, key in OPEN)
                count.update(
                    openings=int(key in OPEN),
                    end_changes=int(key in EDIT or key == "manual_extension"),
                )
            else:
                require(
                    row["signals"] == []
                    and not any(m["step"] == "notice" for m in row["marks"])
                )
            if key in CARTS:
                require(row["path"] == "cart")
                verify_cart(
                    row,
                    key
                    not in (
                        "initial",
                        "cancel_cart",
                        "pre_start",
                        "expired",
                        "after_end",
                    ),
                )
                count["carts"] += 1
            elif row["path"] == "job":
                side = "start" if key == "job_start" else "end"
                require(
                    row["actor"] == "guest"
                    and row["result"] == {"due": a[side], "status": "complete"}
                )
                require(
                    row["began"] >= a[side]
                    and b["stored"] == (97500 if side == "start" else 111000)
                )
                count["jobs"] += 1
            elif key == "guest_denied":
                require(row["result"] == 401 and a == b and not row["marks"])
                count["denials"] += 1
            else:
                require(row["result"] == (200 if row["path"] == "rest" else None))
                require(
                    [m["step"] for m in row["marks"][:2]]
                    == [
                        "woocommerce_before_product_object_save",
                        "woocommerce_after_product_object_save",
                    ]
                )
                count["manual_saves"] += 1
        require(
            rows["open"]["after"]["instance"] != rows["reopen"]["after"]["instance"]
        )
        for key, from_, to in (
            ("meta_and_end", 0, 1),
            ("modify_meta", 1, 2),
            ("delete_meta", 2, 0),
        ):
            a, b = rows[key]["before"], rows[key]["after"]
            require(
                a["end"] != b["end"]
                and a["attribute"] == from_
                and b["attribute"] == to
            )
        for field in ("before", "after", "pending", "jobs", "writes"):
            require(rows["paired_both"][field] == rows["paired_baseline"][field])
        require(
            rows["changed_start"]["before"]["instance"]
            != rows["changed_start"]["after"]["instance"]
        )
        require(rows["amount_and_end"]["after"]["sale"] == 97501)
        require(
            rows["pre_start"]["done"]
            < rows["plan"]["after"]["start"]
            <= rows["effective"]["began"]
        )
        require(rows["effective"]["after"]["stored"] == 111000)
        edit = rows["manual_extension"]
        require(edit["before"]["stored"] == (97500 if idx == 0 else 111000))
        require(
            edit["after"]["stored"] == 97500
            and edit["after"]["end"] == edit["before"]["end"] + 2
        )
        require(
            rows["expired"]["before"]["stored"] == 97500
            and rows["expired"]["began"] > rows["expired"]["before"]["end"]
        )
    return dict(count)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        result = measure()
        grade(result)
        REPORT.write_text(json.dumps(result, separators=(",", ":")) + "\n")
    print(json.dumps(grade(json.loads(REPORT.read_bytes())), indent=2))

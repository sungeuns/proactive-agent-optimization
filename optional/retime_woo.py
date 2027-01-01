"""Local Woo manager saves and the in-process earlier-check signal."""

import argparse
import hashlib
import json
import shutil
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from tools.sale_times import require

from . import lead_woo as native

REPORT = native.REPORT.with_name("retime-woo.json")
WC = native.runtime.ROOT / "woocommerce"
PLUGIN = WC / "offerwatch-retime/offerwatch-retime.php"
AGENDA = WC / "offerwatch-agenda/offerwatch-agenda.php"
BOOT = r"""
if ($role==='retime_woo') {
    if ($input['path']==='box') define('WP_ADMIN',true);
    $config=$input['config'];
    if ($config!=='noopt') define('OFFERWATCH_RETIME',$config==='different'?[10]:[11]);
    define('OFFERWATCH_AGENDA',$config==='unlisted'?[10]:[11]);
    if (in_array($config,['noagenda','baseline'],true)) {
        $GLOBALS['wp_filter']['option_active_plugins'][10][]=['function'=>static function($paths) use ($config) {
            $off=$config==='baseline'?'offerwatch-retime':'offerwatch-agenda';
            return array_values(array_diff($paths,[$off.'/'.$off.'.php']));
        },'accepted_args'=>1];
    }
}
"""
ROLE = r"""
if ($role==='retime_woo') {
    require_once __DIR__.'/patch.php';
    if ($input['path']==='rest') require_once __DIR__.'/store_return.php';
    require_once __DIR__.'/hooks.php';
    offerwatch_patch_guard();
    if (!WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()) exit(1);
    $path=$input['path'];
    if ($path==='activate') {
        require_once ABSPATH.'wp-admin/includes/plugin.php';
        $operator=get_user_by('login','local-operator');
        if (!$operator || !user_can($operator,'activate_plugins')) exit(1);
        wp_set_current_user($operator->ID);
        foreach (['offerwatch-agenda','offerwatch-retime'] as $slug) {
            $result=activate_plugin($slug.'/'.$slug.'.php');
            if (is_wp_error($result)) throw new RuntimeException($result->get_error_code());
        }
        ow_reply(['plugins'=>get_option('active_plugins')]);
    }
    $loaded=[function_exists('OfferWatch\\Agenda\\hint'),function_exists('OfferWatch\\Retime\\enabled')];
    $environment=wp_get_environment_type();
    $scope=[in_array(11,OFFERWATCH_AGENDA,true),
        defined('OFFERWATCH_RETIME') && in_array(11,OFFERWATCH_RETIME,true)];
    $actor=$input['actor'];
    if ($actor!=='guest') {
        $name=match($actor){'manager'=>'lead-manager','admin'=>'local-operator','author'=>'rt-author'};
        $u=get_user_by('login',$name);
        if (!$u && $actor==='author') {
            $uid=wp_insert_user(['user_login'=>$name,'role'=>'author','user_pass'=>bin2hex(random_bytes(24))]);
            if (is_wp_error($uid)) exit(1);
            $u=get_user_by('id',$uid);
        }
        if (!$u) exit(1);
        wp_set_current_user($u->ID);
    }
    $can=current_user_can('manage_woocommerce') && current_user_can('edit_post',11);
    $p=wc_get_product(11);
    if (!$p || !$p->is_type('simple') || $p->get_regular_price()!=='111000') exit(1);
    $marks=[];$signals=[];$writes=0;$observer_writes=0;
    if (isset($input['guard'])) {
        $guard=$input['guard'];
        if ($guard==='password'||$guard==='clear_password') {
            if (wp_update_post(['ID'=>11,'post_password'=>$guard==='password'?wp_generate_password(20,false):''])!==11) exit(1);
        }
        if ($guard==='shop_closed') update_option('woocommerce_coming_soon','yes');
        if ($guard==='shop_open') update_option('woocommerce_coming_soon','no');
        if ($guard==='direct') {
            add_action('woocommerce_before_product_object_save',static function($v) use ($input) {
                if ($v->get_id()===11) $v->set_date_on_sale_from($input['target']);
            },95);
        }
        if ($guard==='actor') add_action('woocommerce_after_product_object_save',static fn()=>wp_set_current_user(0),50);
        if ($guard==='cross') {
            $input['params']['date_on_sale_from']=time()+2;
            add_action('woocommerce_before_product_object_save',static function($v) {
                $left=$v->get_date_on_sale_from('edit')->getTimestamp()-time();
                if ($left>0 && $left<=2) sleep($left);
            },95);
        }
    }
    add_filter('query',static function($sql) use (&$writes,&$observer_writes) {
        if (preg_match('/^\s*(UPDATE|INSERT|DELETE|REPLACE|ALTER|CREATE|DROP)\b/i',$sql)) {
            $writes++;
            foreach (debug_backtrace(DEBUG_BACKTRACE_IGNORE_ARGS) as $row) {
                if (basename($row['file']??'')==='offerwatch-retime.php') {
                    $observer_writes++;
                    break;
                }
            }
        }
        return $sql;
    });
    $jobs=0;$observer_jobs=0;$http=0;$mail=0;
    add_action('action_scheduler_stored_action',static function() use (&$jobs,&$observer_jobs) {
        $jobs++;
        foreach (debug_backtrace(DEBUG_BACKTRACE_IGNORE_ARGS) as $row) {
            if (basename($row['file']??'')==='offerwatch-retime.php') {
                $observer_jobs++;
                break;
            }
        }
    });
    add_filter('pre_http_request',static function($value) use (&$http) { $http++; return $value; },1);
    add_filter('pre_wp_mail',static function($value) use (&$mail) { $mail++; return $value; },1);
    foreach (['woocommerce_before_product_object_save','woocommerce_update_product','woocommerce_after_product_object_save'] as $h) {
        add_action($h,static function($v) use($h,&$marks) {
            if ((is_object($v)?$v->get_id():(int)$v)===11) $marks[]=[$h,(int)get_post_meta(11,'_sale_price_dates_from',true)];
        },15);
    }
    add_action('wc_offerwatch_retime_earlier',static function($e) use (&$signals,&$marks,$input){
        if (array_keys($e)!==['product','sku','read','previous','check_at']) exit(1);
        $signals[]=$e;
        $marks[]=['earlier',(int)get_post_meta(11,'_sale_price_dates_from',true)];
        if ($input['fail']??false) throw new RuntimeException('Offline observer stopped');
    });
    $raw=static function(){
        $p=wc_get_product(11);
        return ['start'=>(int)get_post_meta(11,'_sale_price_dates_from',true),
                'end'=>(int)get_post_meta(11,'_sale_price_dates_to',true),
                'sku'=>$p->get_sku('edit'),'status'=>$p->get_status('edit'),
                'stock'=>$p->get_stock_status('edit'),'visibility'=>$p->get_catalog_visibility('edit'),
                'protected'=>get_post(11)->post_password!=='','closed'=>get_option('woocommerce_coming_soon')==='yes'];
    };
    $before=$raw();
    $status=null;
    $began=time();
    $params=$input['params'];
    $hint=null;
    if ($path==='rest') {
        $status=sr_write($p,$params)['status'];
    } elseif ($path==='box') {
        $_POST=$params;
        WC_Meta_Box_Product_Data::save(11,get_post(11));
    } elseif ($path==='crud') {
        if (is_wp_error($p->set_props($params))) exit(1);
        $p->save();
    } elseif ($path==='burst') {
        foreach ($params as $from) {
            $p->set_date_on_sale_from($from);
            $p->save();
        }
    } elseif ($path==='guest') {
        $res=rest_do_request(new WP_REST_Request('GET','/wc/store/v1/products/11'));
        $status=$res->get_status();
        $data=json_decode(wp_json_encode($res->get_data()),true);
        $hint=$data['extensions']['offerwatch-agenda']??null;
        if (isset($data['extensions']['offerwatch-retime'])) exit(1);
    } else exit(1);
    $end=time();
    $open_hook=current_filter()?:null;
    $after=$raw();
    $pending=[];
    foreach (['start','end'] as $side) {
        $ids=as_get_scheduled_actions(['hook'=>"wc_product_{$side}_scheduled_sale",
             'args'=>['product_id'=>11],'group'=>'woocommerce-sales',
             'status'=>ActionScheduler_Store::STATUS_PENDING,'per_page'=>2],'ids');
        $pending[$side]=$ids?ow_sale_job(11,$side)[1]:null;
    }
    if (did_action('woocommerce_webhook_delivery') || as_has_scheduled_action('woocommerce_deliver_webhook_async')) exit(1);
    ow_reply(compact('path','actor','can','before','status','began','end','after','pending','marks','signals','hint',
                     'loaded','writes','observer_writes','environment','scope',
                     'open_hook','jobs','observer_jobs','http','mail'));
}
"""


@contextmanager
def store():
    runtime = native.runtime
    orig = runtime.store
    unpack = runtime.unpack

    def install(dest):
        unpack(dest)
        for source in (AGENDA, PLUGIN):
            folder = dest / "wordpress/wp-content/plugins" / source.parent.name
            folder.mkdir()
            shutil.copyfile(source, folder / source.name)

    @contextmanager
    def inject(*a, **kw):
        path = runtime.HERE / "bootstrap.php"
        require(
            path.parent.parent == Path("/tmp") and path.parent.name.startswith("tmp")
        )
        data = path.read_text()
        require(data.count("ob_start();") == 1)
        data = data.replace(
            "['prices','cart_window']", "['prices','cart_window','retime_woo']"
        )
        path.write_text(data.replace("ob_start();", BOOT + "ob_start();"))
        with orig(*a, **kw) as ask:
            yield ask

    with (
        patch.object(native, "ROLE", native.ROLE + ROLE),
        patch.object(runtime, "store", inject),
        patch.object(runtime, "unpack", install),
        native.shop() as (ask, ids, _),
    ):
        require(ids["LEAD-B"] == 11)

        def run(path, params=None, actor="manager", config="both", **opts):
            return ask(
                "retime_woo",
                op="test",
                path=path,
                params=params or {},
                actor=actor,
                config=config,
                **opts,
            )

        active = run("activate")
        yield run, ask, active


def rest(t, e):
    def utc(stamp):
        return (
            datetime.fromtimestamp(stamp, ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%S")
            if stamp
            else ""
        )

    return {
        "sale_price": "97500" if t else "",
        "date_on_sale_from_gmt": utc(t),
        "date_on_sale_to_gmt": utc(e),
    }


def box(day, last):
    return {
        "_regular_price": "111000",
        "_sale_price": "97500",
        "_sku": "LEAD-B",
        "product-type": "simple",
        "_sale_price_dates_from": day.isoformat(),
        "_sale_price_dates_to": last.isoformat(),
    }


def run_shop(direction):
    with store() as (run, ask, active):
        t = int(time.time()) + 300
        end = t + 2000
        day = datetime.now(ZoneInfo("Asia/Seoul")).date() + timedelta(days=3)
        records = {}

        def add(name, *args, **kwargs):
            require(name not in records)
            row = run(*args, **kwargs)
            print(
                name,
                row["status"],
                row["can"],
                row["after"]["start"],
                len(row["signals"]),
                flush=True,
            )
            records[name] = row

        add("initial", "rest", rest(t + 600, end))
        add("announced", "guest", actor="guest")
        add("earlier", "rest", rest(t + 500, end))
        add("seen", "guest", actor="guest")
        add("same", "rest", rest(t + 500, end))
        add("price_only", "rest", {"sale_price": "97000"})
        add(
            "end_only",
            "rest",
            {"date_on_sale_to_gmt": rest(t, end + 300)["date_on_sale_to_gmt"]},
        )
        add("later", "rest", rest(t + 800, end))
        add(
            "earlier_again",
            "rest",
            rest(t + 700, end - 200) | {"sale_price": "99000"},
            actor="admin",
        )
        add("repeat", "burst", [t + 600, t + 600, t + 550, t + 650, t + 650, t + 500])
        add("listener_failed", "crud", {"date_on_sale_from": t + 450}, fail=True)
        add(
            "late_edit",
            "crud",
            {"date_on_sale_from": t + 400},
            guard="direct",
            target=t + 350,
        )
        add("lost_manager", "crud", {"date_on_sale_from": t + 300}, guard="actor")
        add("clear", "rest", rest(None, None))
        add("restore", "rest", rest(t + 200, end))
        add("live_now", "rest", rest(t - 350, end))
        add("new_plan", "rest", rest(t + 800, end))
        add("admin_save", "box", box(day + timedelta(days=2), day + timedelta(days=5)))
        add("admin_advance", "box", box(day, day + timedelta(days=5)))
        add("admin_seen", "guest", actor="guest")
        add("admin_repeat", "box", box(day, day + timedelta(days=5)))
        add("denied_guest", "rest", rest(t + 900, end), actor="guest")
        add("denied_author", "rest", rest(t + 900, end), actor="author")
        # Ensure each inactive configuration really moves the stored schedule.
        controls = [
            "baseline",
            "unlisted",
            "different",
            "noagenda",
            "noopt",
            "guest_save",
            "author_save",
            "production",
        ]
        for i, key in enumerate(controls[::direction]):
            actor = {"guest_save": "guest", "author_save": "author"}.get(key, "manager")
            config = key if key in controls[:5] else "both"
            add(
                key,
                "crud",
                {"date_on_sale_from": t + 850 - 10 * i},
                actor=actor,
                config=config,
                production=key == "production",
            )
        fields = {
            "rename": ("sku", "LEAD-AUX", "LEAD-B"),
            "hide": ("catalog_visibility", "hidden", "visible"),
            "out": ("stock_status", "outofstock", "instock"),
            "private": ("status", "private", "publish"),
            "zero": ("sku", "0", "LEAD-B"),
            "missing_end": ("date_on_sale_to", "", end),
        }
        for i, key in enumerate(list(fields)[::direction]):
            field, bad, good = fields[key]
            value = t + 700 - 40 * i
            add(key, "crud", {"date_on_sale_from": value, field: bad})
            add(
                key + "_restore", "crud", {"date_on_sale_from": value - 20, field: good}
            )
        add("protected", "crud", {"date_on_sale_from": t + 400}, guard="password")
        add("unprotect", "crud", {"date_on_sale_from": t + 500}, guard="clear_password")
        add("closed", "crud", {"date_on_sale_from": t + 350}, guard="shop_closed")
        add("reopen", "crud", {"date_on_sale_from": t + 500}, guard="shop_open")
        add("restored", "crud", {"date_on_sale_from": t + 350})
        add("null_end", "crud", {"date_on_sale_from": t + 300, "date_on_sale_to": None})
        for config in ("baseline", "both")[::direction]:
            add(
                "postpone_" + config,
                "crud",
                {"date_on_sale_from": t + 600},
                config=config,
            )
            add(
                "advance_" + config,
                "crud",
                {"date_on_sale_from": t + 500},
                config=config,
            )
        add("changed_at_start", "crud", {}, guard="cross")
        add("final", "guest", actor="guest")
        return {
            "version": ask("versions"),
            "orders": ask("orders")["count"],
            "active": active,
            "day": day.isoformat(),
            "t": t,
            "records": records,
        }


def measure():
    return {
        "plugin_sha256": hashlib.sha256(PLUGIN.read_bytes()).hexdigest(),
        "agenda_sha256": hashlib.sha256(AGENDA.read_bytes()).hexdigest(),
        "shops": [run_shop(i) for i in (1, -1)],
    }


def targets(shop):
    t = shop["t"]
    day = int(
        datetime.fromisoformat(shop["day"])
        .replace(tzinfo=ZoneInfo("Asia/Seoul"))
        .timestamp()
    )
    return {
        "earlier": [(t + 600, t + 500)],
        "earlier_again": [(t + 800, t + 700)],
        "repeat": [(t + 700, t + 600), (t + 600, t + 550), (t + 650, t + 500)],
        "listener_failed": [(t + 500, t + 450)],
        "admin_advance": [(day + 2 * 86400, day)],
        "restored": [(t + 500, t + 350)],
        "null_end": [(t + 350, t + 300)],
        "advance_both": [(t + 600, t + 500)],
    }


def check_row(name, row, expected):
    before, after = row["before"], row["after"]
    require(
        row["observer_writes"]
        == row["observer_jobs"]
        == row["mail"]
        == row["http"]
        == 0
    )
    require(
        row["loaded"]
        == [
            name != "noagenda",
            name not in ("baseline", "postpone_baseline", "advance_baseline"),
        ]
    )
    require(row["scope"] == [name != "unlisted", name not in ("different", "noopt")])
    require(row["environment"] == ("production" if name == "production" else "local"))
    require(row["can"] == (row["actor"] in ("admin", "manager")))
    require(row["began"] <= row["end"])
    for k in ("start", "end"):
        require(row["pending"][k] == (after[k] if after[k] > row["end"] else None))
    if row["path"] in ("rest", "guest"):
        require(
            row["status"] == {"denied_guest": 401, "denied_author": 403}.get(name, 200)
        )
    else:
        require(row["status"] is None)
    require(
        row["open_hook"]
        == (
            "woocommerce_after_product_object_save"
            if name == "listener_failed"
            else None
        )
    )
    if row["path"] == "guest":
        hint = [] if name == "final" else {"check_at": after["start"]}
        require(row["hint"] == hint and row["actor"] == "guest")
    else:
        require(row["hint"] is None)
    if row["path"] == "guest" or name.startswith("denied_"):
        require(not row["signals"] and not row["marks"] and before == after)
        return 0
    require(len(row["signals"]) == len(expected))
    for signal, (previous, check) in zip(row["signals"], expected, strict=True):
        read = signal["read"]
        require(
            type(read) is int
            and row["began"] <= read <= row["end"]
            and read < check < previous
        )
        require(
            signal
            == {
                "product": 11,
                "sku": "LEAD-B",
                "read": read,
                "previous": previous,
                "check_at": check,
            }
        )
        require(row["can"] and before["sku"] == after["sku"] == "LEAD-B")
        for state in (before, after):
            require(
                state["status"] == "publish"
                and state["stock"] == "instock"
                and state["visibility"] == "visible"
            )
            require(not state["closed"] and not state["protected"])
    times = [after["start"]]
    if name == "repeat":
        base = before["start"] - 700
        times = [base + n for n in (600, 600, 550, 650, 650, 500)]
    previous = before["start"]
    sequence = []
    for target in times:
        sequence.extend(
            [
                ["woocommerce_before_product_object_save", previous],
                ["woocommerce_update_product", target],
                ["woocommerce_after_product_object_save", target],
            ]
        )
        if (previous, target) in expected:
            sequence.append(["earlier", target])
        previous = target
    require(previous == after["start"] and sequence == row["marks"])
    return len(times)


def grade(data):
    from collections import Counter

    require(data["plugin_sha256"] == hashlib.sha256(PLUGIN.read_bytes()).hexdigest())
    require(data["agenda_sha256"] == hashlib.sha256(AGENDA.read_bytes()).hexdigest())
    require(len(data["shops"]) == 2)
    counts = Counter()
    channels = Counter()
    for shop, direction in zip(data["shops"], (1, -1), strict=True):
        require(shop["version"]["woocommerce"] == "11.4.1" and shop["orders"] == 0)
        require(
            shop["active"]["plugins"]
            == [
                f"{k}/{k}.php"
                for k in ("offerwatch-agenda", "offerwatch-retime", "woocommerce")
            ]
        )
        rows = shop["records"]
        expected = targets(shop)
        require(len(rows) == 55 and set(expected) <= set(rows))
        previous = None
        for name, row in rows.items():
            if previous:
                require(previous["end"] <= row["began"])
                for k in ("start", "end", "sku", "status", "visibility", "stock"):
                    require(row["before"][k] == previous["after"][k])
            previous = row
            saved = check_row(name, row, expected.get(name, []))
            channels[row["path"]] += len(row["signals"])
            counts.update(
                saves=saved,
                announcements=len(row["signals"]),
                guest_reads=int(row["path"] == "guest"),
                denied=int(name.startswith("denied_")),
                exceptions=int(row["open_hook"] is not None),
            )
        require(rows["live_now"]["after"]["start"] < rows["live_now"]["began"])
        require(rows["late_edit"]["after"]["start"] == shop["t"] + 350)
        require(
            rows["admin_advance"]["after"]["end"]
            == expected["admin_advance"][0][1] + 6 * 86400 - 1
        )
        require(rows["clear"]["after"]["start"] == rows["clear"]["after"]["end"] == 0)
        require(
            rows["null_end"]["after"]["end"] == rows["null_end"]["before"]["end"] > 0
        )
        require(
            rows["protected"]["after"]["protected"]
            and rows["closed"]["after"]["closed"]
        )
        cross = rows["changed_at_start"]
        require(cross["began"] <= cross["after"]["start"] <= cross["end"])
        for key, field, value in (
            ("rename", "sku", "LEAD-AUX"),
            ("zero", "sku", "0"),
            ("hide", "visibility", "hidden"),
            ("private", "status", "private"),
            ("out", "stock", "outofstock"),
            ("missing_end", "end", 0),
        ):
            bad, good = rows[key], rows[key + "_restore"]
            require(bad["after"][field] == value and good["after"][field] != value)
            require(
                good["after"]["start"] < bad["after"]["start"] < bad["before"]["start"]
            )
        disabled, enabled = (rows["advance_" + key] for key in ("baseline", "both"))
        for k in ("before", "after", "pending", "writes", "jobs"):
            require(disabled[k] == enabled[k])
        require(
            (list(rows).index("advance_baseline") < list(rows).index("advance_both"))
            == (direction == 1)
        )
    return {"counts": dict(counts), "announcements_by_path": dict(channels)}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        data = measure()
        grade(data)
        REPORT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    print(json.dumps(grade(json.loads(REPORT.read_bytes())), indent=2))

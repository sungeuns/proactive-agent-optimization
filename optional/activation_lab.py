"""Ephemeral manager writes and public reads for a real wall-clock sale change."""

import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from time import time_ns
from unittest.mock import patch

from .unseen import sources
from .unseen_hint import change
from .unseen_store import locked
from .woo import runtime

ROLE = r"""
if ($role==='activation') {
    require __DIR__.'/store_return.php';
    require_once __DIR__.'/fixture.php';
    require_once __DIR__.'/rest.php';
    $p=wc_get_product(wc_get_product_id_by_sku('LT-83'));
    if (!$p || $p->get_sku()!=='LT-83' || $p->get_regular_price()!=='150000'
        || !$p->is_type('simple') || $p->get_status()!=='publish') exit(1);
    $id=$p->get_id();
    if ($input['op']==='install') {
        require_once ABSPATH.'wp-admin/includes/plugin.php';
        $status=activate_plugin('offerwatch-window/offerwatch-window.php');
        if (is_wp_error($status)) exit(1);
        file_put_contents(getenv('OW_LAB').'/lab-label.json',wp_json_encode([$id=>'105000']));
        ow_reply(['installed'=>true]);
    }
    $plugin=function_exists('OfferWatch\\Window\\window');
    if ($input['op']==='write') {
        $body=$input['body'];
        if (!str_contains($body,'LT-83') || strlen($body)>4096 ||
            preg_match('/<(?!\/?(?:p|span|time)\b)/i',$body)) exit(1);
        foreach (['begin','end'] as $k) if (!is_int($input[$k])||abs(time()-$input[$k])>300) exit(1);
        if (!in_array($input['price'],[95000,105000],true)) exit(1);
        update_option('woocommerce_coming_soon','no');
        $who=sr_select('manager');
        if ($who['unfiltered'] || !current_user_can('edit_post',$id)) exit(1);
        if ($plugin) {
            if (!in_array($input['label'],['105000','another-2'],true)) exit(1);
        }
        ow_terms(['threshold'=>110000,'cost'=>$input['freight'] ? 6000 : 5000]);
        $data = ['sale_price'=>(string)$input['price'],
            'date_on_sale_from_gmt'=>gmdate('Y-m-d\TH:i:s',$input['begin']),
            'date_on_sale_to_gmt'=>gmdate('Y-m-d\TH:i:s',$input['end'])];
        if (!$input['omit']) $data['description']=$body;
        $response=sr_write($p,$data);
        if ($plugin && $response['status']===200)
            file_put_contents(getenv('OW_LAB').'/lab-label.json',wp_json_encode([$id=>$input['label']]));
        ow_reply($response);
    }
    if ($input['op']!=='read'||get_current_user_id()!==0) exit(1);
    $ld=ow_page($id)['schema']['offers'][0] ?? [];
    $req=new WP_REST_Request('GET','/wc/store/v1/products/'.$id);
    $res=rest_do_request($req);
    $api=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
    if ($res->get_status()!==200||$api['sku']!=='LT-83'||$api['id']!==$id) exit(1);
    $extension=[];
    if ($plugin) {
        $check=bin2hex(random_bytes(16));
        $_SERVER['HTTP_X_OFFERWATCH_CHECK']=$check;
        $extension=['binding'=>null];
        add_filter('rest_request_after_callbacks',static function($resp,$handler,$req) use (&$extension,$id,$check) {
            if ($req->get_route()==='/wc/store/v1/cart/add-item' && !is_wp_error($resp)) {
                $row=json_decode(wp_json_encode($resp->get_data()['items'][0]),true,32,JSON_THROW_ON_ERROR);
                if ($row['id']!==$id) exit(1);
                $w=$row['extensions']['offerwatch-window']??null;
                if ($w) {
                    if ($w['check']!==$check || !wp_is_uuid($w['instance'],4)) exit(1);
                    unset($w['check']);
                    $extension['binding']=$w+['matched'=>true,'unit'=>$row['prices']['price']];
                }
            }
            return $resp;
        },500,3);
    }
    $cart=offerwatch_rest($id,[]);
    ow_reply(['id'=>$id,'sku'=>$api['sku'],'html'=>$api['description'],
       'unit'=>$api['prices']['price'],'currency'=>$api['prices']['currency_code'],
       'scale'=>$api['prices']['currency_minor_unit'],'active'=>$api['on_sale'],
       'available'=>$api['is_in_stock'] && $api['is_purchasable'],
       'public'=>[$ld['validFrom']??null,$ld['validThrough']??null],
       'stored'=>[$p->get_date_on_sale_from()?->getTimestamp(),$p->get_date_on_sale_to()?->getTimestamp()],
       'cart'=>$cart]+$extension);
}
"""
FORMATS = ("plain", "both", "cue")
SKU = "LT-83"
SALE = "105000"
ORIGINAL = locked()["extra-11"]


def now():
    return time_ns() // 1000000


def stamp(s):
    return datetime.fromtimestamp(s, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def facts(start, price=105000, *, tag=SALE, delay=0, until=70):
    return {
        "sku": SKU,
        "identifier": tag,
        "price": str(price),
        "priceCurrency": "KRW",
        "validFrom": stamp(start + delay),
        "validThrough": stamp(start + until),
    }


def markup(style, values):
    template = change(ORIGINAL, "both") if style == "cue" else ORIGINAL
    return sources(template, values)[int(style == "both")]


@contextmanager
def shops(styles=FORMATS, *, window=False):
    home = runtime.HERE
    program = (home / "bootstrap.php").read_text()
    flag = "if ($role==='store_return')"
    if program.count(flag) != 1:
        raise ValueError("Unknown lab")
    folder = str(home).replace("\\", "\\\\").replace("'", "\\'")
    text = program.replace(flag, ROLE + flag).replace("__DIR__", "'" + folder + "'")
    if window:
        flag = "if ($role === 'cart_window') {"
        if text.count(flag) != 1:
            raise ValueError("Missing private config location")
        text = text.replace(
            flag,
            """
if ($role==='activation' && is_file($dir.'/lab-label.json')) {
    define('OFFERWATCH_WINDOW',json_decode(file_get_contents($dir.'/lab-label.json'),true,8,JSON_THROW_ON_ERROR));
}
"""
            + flag,
        )
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp, ExitStack() as stack:
        (Path(tmp) / "bootstrap.php").write_text(text)
        stack.enter_context(patch.object(runtime, "HERE", Path(tmp)))
        stores = {
            f: stack.enter_context(
                runtime.store(zone="Asia/Seoul", bytecode=True, window=window)
            )
            for f in styles
        }
        for ask in stores.values():
            ask("seed", items=[{"sku": SKU, "price": 150000}])
            if window and not ask("activation", op="install")["installed"]:
                raise ValueError("Missing local extension")
        yield stores


def call(ask, **params):
    before = now()
    result = ask("activation", **params)
    return {"from_ms": before, "reply": result, "to_ms": now()}


def all_shops(stores, params):
    with ThreadPoolExecutor(max_workers=len(stores)) as pool:
        jobs = {f: pool.submit(call, ask, **params(f)) for f, ask in stores.items()}
    return {f: job.result() for f, job in jobs.items()}


def write(
    stores,
    start,
    price=105000,
    *,
    delay=0,
    until=70,
    tag=SALE,
    freight=False,
    omit=False,
):
    item = facts(start, price, delay=delay, until=until, tag=tag)
    return all_shops(
        stores,
        lambda f: {
            "op": "write",
            "begin": start + delay,
            "end": start + until,
            "price": price,
            "label": tag,
            "body": markup(f, item),
            "freight": freight,
            "omit": omit,
        },
    )


def read(stores):
    return all_shops(stores, lambda _: {"op": "read"})

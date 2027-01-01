"""Unmodified WooCommerce routes in a disposable CLI-only store. No extension."""

from pathlib import Path

from .woo import runtime

HERE = Path(__file__).resolve().parent

ROUTE = """
if ($role==='firstinbox') {
    $_SERVER['REQUEST_URI']='/wp-json/wc/store/v1/'.(($input['op']??'')==='products'?'products':'cart');
}
"""

ACTIONS = """
if ($op==='seed' || $op==='commit') {
    $prices=$input['prices'];
    ib_ok(is_array($prices) && array_is_list($prices) && $prices && count($prices)<=10);
    foreach ($prices as $price) ib_ok(is_int($price) && $price>0 && $price<110000);
}
if ($op==='commit') {
    $ids=get_option('ow_ib_ids');
    $stock=$input['stock'];
    ib_ok(is_array($stock) && array_is_list($stock) && count($stock)===count($prices));
    foreach ($stock as $value) ib_ok(is_bool($value));
    $fee=$input['fee'];
    $ttl=$input['ttl'];
    ib_ok(is_array($ids) && count($prices)===count($ids) && is_int($fee)
        && $fee>=0 && $fee<1000000000 && is_int($ttl) && $ttl>0 && $ttl<=3600);
    $until=time()+$ttl;
    foreach ($ids as $slot=>$id) {
        $p=wc_get_product($id);
        $p->set_sale_price((string)$prices[$slot]);
        $p->set_price((string)$prices[$slot]);
        $p->set_date_on_sale_to($until);
        $p->set_stock_status($stock[$slot]?'instock':'outofstock');
        ib_ok($p->save()===$id);
        $saved=wc_get_product($id);
        ib_ok((int)$saved->get_price()===$prices[$slot] && $saved->is_in_stock()===$stock[$slot]);
        ib_ok($saved->get_date_on_sale_to()->getTimestamp()===$until);
    }
    ib_shipping(110000,$fee);
    $at=time();
    ib_ok($at<$until);
    ow_reply(compact('at','until'));
}
if ($op==='products') {
    $page=$input['page']??1;
    $per=$input['per_page']??100;
    ib_ok(is_int($page) && $page>0 && is_int($per) && $per>0 && $per<=100);
    $req=new WP_REST_Request('GET','/wc/store/v1/products');
    $req->set_query_params(['orderby'=>'id','order'=>'asc','per_page'=>$per,'page'=>$page]);
    $server=rest_get_server();
    $start=time();
    $res=apply_filters('rest_post_dispatch',rest_do_request($req),$server,$req);
    ib_ok($res->get_status()===200 && !get_current_user_id());
    $data=apply_filters('rest_pre_echo_response',$server->response_to_data($res,false),$server,$req);
    $body=wp_json_encode($data,JSON_THROW_ON_ERROR);
    $headers=$res->get_headers();
    ib_ok(isset($headers['X-WP-Total'],$headers['X-WP-TotalPages']));
    ow_reply([$start,time(),[200],strlen($body),(int)$headers['X-WP-Total'],(int)$headers['X-WP-TotalPages'],$body]);
}
if ($op==='hide') {
    ib_ok(is_bool($input['value']));
    $setting=$input['value']?'yes':'no';
    update_option('woocommerce_hide_out_of_stock_items',$setting);
    wc_delete_product_transients();
    ib_ok(get_option('woocommerce_hide_out_of_stock_items')===$setting);
    ow_reply([$setting]);
}
"""


def prepare(folder):
    """Run via runtime.store() with runtime.HERE patched to this temporary directory.

    seed(prices), commit(prices,stock,fee,ttl), products(page=1,per_page=100),
    prime/return/fresh(slot,raw=False), hide(value), end(). If raw=True,
    never persist the private last element of a cart result.
    """
    path = Path(folder)
    boot = (runtime.HERE / "bootstrap.php").read_text()
    setup = "require ABSPATH.'wp-settings.php';"
    first = "if ($role==='discovery') {"
    if boot.count(setup) != 1 or boot.count(first) != 1:
        raise ValueError("Unexpected bootstrap")
    source = (HERE / "catch_renew_firstinbox_store.php").read_text()
    for a, b in [
        ("$op=$input['op'];", "$op=$input['op'];" + ACTIONS),
        (
            "if (!$errors || count($out)>1) break;",
            "if ($op==='return' || !$errors || count($out)>1) break;",
        ),
        ("$out=[];", "$cart=$op==='return'?$cart:$request('');\n    $out=[];"),
        ("&$bytes,&$token)", "&$bytes,&$token,&$body)"),
        (
            "$res=rest_do_request($req);",
            "$res=apply_filters('rest_post_dispatch',rest_do_request($req),rest_get_server(),$req);",
        ),
        (
            "return [$slot,$at,time(),$codes,$bytes,$out];",
            """ib_ok(empty($cart['extensions']));
    $result=[$slot,$at,time(),$codes,$bytes,$out,[]];
    if (($GLOBALS['input']['raw']??false)===true) $result[]=$body;
    return $result;""",
        ),
    ]:
        if source.count(a) != 1:
            raise ValueError(a)
        source = source.replace(a, b)
    (path / "bootstrap.php").write_text(
        boot.replace(setup, ROUTE + setup).replace(
            first, "if ($role==='firstinbox') require __DIR__.'/store.php';\n" + first
        )
    )
    (path / "store.php").write_text(source)

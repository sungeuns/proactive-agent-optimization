"""Temporary store helpers for multi-item native guest carts and field selection."""

from pathlib import Path

from . import catch_renew_firstdesk_seller_live as previous

runtime = previous.runtime
HERE = Path(__file__).resolve().parent

EXTRA = """
if ($op==='rates') {
    $fee=$input['fee'];
    $threshold=$input['threshold'];
    ib_ok(is_int($fee) && $fee>=0 && $fee<1000000000 && is_int($threshold)
        && $threshold>0 && $threshold<2000000000);
    ib_shipping($threshold,$fee);
    ow_reply([$fee,$threshold]);
}
if ($op==='basket') {
    $key=$input['key'];
    $slots=$input['slots'];
    $ids=get_option('ow_ib_ids');
    ib_ok(is_int($key) && $key>=0 && $key<100000 && is_array($slots)
        && array_is_list($slots) && count($slots)<=20);
    foreach ($slots as $slot) ib_ok(is_int($slot) && isset($ids[$slot]));
    $file=getcwd()."/basket-$key";
    $nonce=$token=null;
    if (!$slots) {
        ib_ok(is_file($file));
        $_SERVER['HTTP_CART_TOKEN']=$token=file_get_contents($file);
    } else {
        ib_ok(!file_exists($file));
    }
    /* Request helper. */
    $cart=$request('');
    if ($slots) {
        ib_ok(!$cart['items'] && !$cart['coupons']);
        $address=['country'=>'KR','postcode'=>'04524','state'=>''];
        $request('/update-customer',['shipping_address'=>$address,'billing_address'=>$address]);
        foreach ($slots as $slot) $request('/add-item',['id'=>$ids[$slot],'quantity'=>1]);
        if (($input['coupon']??false)===true) ib_ok($request('/apply-coupon',['code'=>'lab3000']));
        ib_ok($token && file_put_contents($file,$token));
        chmod($file,0600);
        $cart=$request('');
    }
    $rows=[];
    foreach ($cart['items'] as $item) {
        $slot=array_search($item['id'],$ids,true);
        ib_ok($slot!==false && $item['sku']==="INBOX-$slot");
        $rows[]=[$slot,$item['quantity'],(int)$item['prices']['price'],(int)$item['totals']['line_total']];
    }
    $t=$cart['totals'];
    $errors=array_column($cart['errors'],'code');
    ib_ok($t['currency_code']==='KRW' && !$t['currency_minor_unit'] && !$t['total_tax']
        && !$t['total_fees'] && empty($cart['extensions']) && !$GLOBALS['current_user']->ID);
    $method=null;
    foreach ($cart['shipping_rates'] as $pack) foreach ($pack['shipping_rates'] as $rate) {
        if ($rate['selected']) {
            ib_ok($method===null && (int)$rate['price']===(int)$t['total_shipping']);
            $method=$rate['method_id'];
        }
    }
    $result=[$key,$at,time(),$codes,$bytes,$rows,[(int)$t['total_items'],(int)$t['total_discount'],
        (int)$t['total_shipping'],(int)$t['total_price'],$errors],$method];
    if (($input['raw']??false)===true) $result[]=$body;
    ow_reply($result);
}
"""
QUERIES = """
    $params=['orderby'=>'id','order'=>'asc','per_page'=>$per,'page'=>$page];
    if (isset($input['include'])) {
        $include=$input['include'];
        ib_ok(is_array($include) && $include && array_is_list($include));
        foreach ($include as $id) ib_ok(is_int($id) && $id>0);
        $params['include']=implode(',',$include);
    }
    if (isset($input['fields'])) {
        $fields=$input['fields'];
        ib_ok(is_string($fields) && preg_match('/^[a-z0-9_.,]+$/D',$fields));
        $params['_fields']=$fields;
    }
    $req->set_query_params($params);
"""


def prepare(folder):
    """Prepare a temporary store before patching runtime.HERE. Never save raw carts."""
    previous.prepare(folder)
    path = Path(folder) / "store.php"
    source = path.read_text()
    marker = "$op=$input['op'];"
    query = "$req->set_query_params(['orderby'=>'id','order'=>'asc','per_page'=>$per,'page'=>$page]);"
    start = source.index("    $codes=[];", source.index("function ib_cart"))
    stop = source.index("    $cart=$request('');", start)
    if source.count(marker) != 1 or source.count(query) != 1:
        raise ValueError("Unexpected parent store source")
    extra = EXTRA.replace("    /* Request helper. */", source[start:stop])
    path.write_text(source.replace(marker, marker + extra).replace(query, QUERIES))

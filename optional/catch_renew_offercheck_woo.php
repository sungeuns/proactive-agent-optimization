<?php
// Disposable, anonymous CLI lab only. This is not a WooCommerce extension.
require_once __DIR__ . '/catch_renew_lotbell_policy.php';
lotbell_guard();
function oc_need($ok): void {
    if (!$ok) throw new RuntimeException('Invalid local OfferCheck experiment');
}
oc_need(getenv('OW_LAB') && DB_HOST==='localhost:'.getenv('OW_LAB').'/store.sock');
const OC_SKUS=['OW-Q','OW-S'];
const OC_KEY='_offerwatch_trial_offercheck';
const OC_PATH='/wc/store/v1/cart';
$ids=array_map('wc_get_product_id_by_sku',OC_SKUS);
oc_need(min($ids)>0 && $ids[0]!==$ids[1] && get_woocommerce_currency()==='KRW'
    && wc_get_price_decimals()===0 && !wc_tax_enabled());

if ($role==='write') {
    [$a,$b,$pair,$ad,$round]=$plan;
    foreach ($ids as $i=>$id) {
        $v=wc_get_product($id);
        $value=(string)($i?$b:$a);
        $v->set_price($value);
        $v->set_sale_price($value);
        $v->set_virtual(true);
        $v->save();
    }
    WC_Product_Variable::sync(wc_get_product_id_by_sku('OW-BED'));
    update_option(OC_KEY,[$pair,$ad,$round],false);
    echo json_encode([get_bloginfo('version'),WC_VERSION,PHP_VERSION],JSON_THROW_ON_ERROR);
    return;
}

oc_need($role==='read' && is_array(get_option(OC_KEY)));
[$pair,$ad,$round]=get_option(OC_KEY);
$products=array_map('wc_get_product',$ids);
$units=array_map(static fn($v)=>(int)$v->get_price(),$products);
add_filter('woocommerce_get_price_html',static function($html,$v) use ($ids,$ad) {
    if ($v->get_id()===$ids[0] && $ad!==null) {
        $html.=' <span>2개 합계 '.number_format($ad).'원</span>';
    }
    return $html;
},20,2);
$label=static function() use ($products) {
    $text=wp_strip_all_tags($products[0]->get_price_html());
    return preg_match('/2개 합계 [0-9,]+원$/u',$text,$m) ? $m[0] : null;
};
// Write only to the temporary cart product. Always restore the catalogue base
// before evaluating quantity again, even if the user added A in separate calls.
add_action('woocommerce_before_calculate_totals',static function($cart) use ($ids,$pair,$round,$units) {
    foreach ($cart->get_cart() as $line) {
        if ($line['variation_id']!==$ids[0]) continue;
        $price=$units[0];
        if ($pair!==null && $line['quantity']===2) {
            $price=$round ? intdiv($pair+1,2) : $pair/2;
        }
        $line['data']->set_price((string)$price);
    }
},20,1);

function oc_cart(array $ids, array $seq): array {
    WC()->cart->empty_cart(false);
    wc_clear_notices();
    $nonce=null;
    $send=static function(?array $item=null) use (&$nonce) {
        $req=new WP_REST_Request($item?'POST':'GET',OC_PATH.($item?'/add-item':''));
        if ($item) {
            oc_need($nonce);
            $req->set_header('Nonce',$nonce);
            $req->set_header('Content-Type','application/json');
            $req->set_body(wp_json_encode($item));
        }
        $res=rest_do_request($req);
        oc_need($res->get_status()===($item?201:200));
        $nonce=$res->get_headers()['Nonce']??null;
        $doc=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
        oc_need(!$doc['errors'] && !$doc['coupons'] && !$doc['fees']);
        return $doc;
    };
    try {
        oc_need(!$send()['items']);
        $after=[];
        foreach ($seq as [$i,$n]) {
            $reply=$send(['id'=>$ids[$i],'quantity'=>$n]);
            $after[]=(int)$reply['totals']['total_price'];
        }
        $cart=$send();
        $t=$cart['totals'];
        oc_need(count($cart['items'])===2 && !$cart['needs_shipping']
            && $t['currency_code']==='KRW' && $t['currency_minor_unit']===0
            && $t['total_items']===$t['total_price'] && $t['total_tax']==='0'
            && $t['total_price']===$reply['totals']['total_price']);
        $lines=[null,null];
        $raw=[null,null];
        foreach ($cart['items'] as $item) {
            $i=array_search($item['sku'],OC_SKUS,true);
            oc_need($i!==false && $item['id']===$ids[$i] && $lines[$i]===null);
            $lines[$i]=[$item['quantity'],(int)$item['prices']['price'],
                (int)$item['totals']['line_total']];
            $high=$item['prices']['raw_prices'];
            $raw[$i]=[$high['precision'],(int)$high['price']];
        }
        return ['steps'=>$after,'lines'=>$lines,'total'=>(int)$t['total_price'],'raw'=>$raw];
    } finally {
        WC()->session->destroy_session();
        WC()->cart->empty_cart(false);
        wc_clear_notices();
    }
}

if (!WC()->cart) wc_load_cart();
$text=$label();
$carts=[];
foreach ($orders as $seq) $carts[]=oc_cart($ids,$seq);
oc_need(!get_current_user_id() && $text===$label());
foreach ($ids as $i=>$id) oc_need((int)wc_get_product($id)->get_price()===$units[$i]);
echo json_encode(compact('units','text','carts'),JSON_THROW_ON_ERROR|JSON_UNESCAPED_UNICODE);

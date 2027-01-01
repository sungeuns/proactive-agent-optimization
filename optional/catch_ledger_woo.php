<?php
// Strictly local WP-CLI guest cart. No checkout, no TCP, no saved buyers.
if (PHP_SAPI !== 'cli' || !defined('WP_CLI') || !WP_CLI || !defined('OFFERWATCH_CHANGES')
    || WP_HOME !== 'http://offerwatch.invalid' || DB_HOST !== 'localhost:'.getenv('OW_LAB').'/store.sock'
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || 'local' !== wp_get_environment_type()
    || get_current_user_id() || $_POST || $_GET || $_COOKIE
    || !preg_match('~^/tmp/ow-wc-[A-Za-z0-9_-]+$~D', getenv('OW_LAB'))
    || getcwd() !== getenv('OW_LAB').'/wordpress' || time() >= OFFERWATCH_CHANGES['until']
    || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0
    || !WC()->cart->is_empty() || WC()->session->has_session()) exit(2);

function ow_l_check($ok): void {
    if (!$ok) throw new RuntimeException();
}
function ow_l_now(): int {
    return (int) floor(microtime(true) * 1000);
}
function ow_l_coupon(): WC_Coupon {
    $id = (int)get_option('ow_ledger_coupon');
    ow_l_check($id > 0 && get_post_type($id)==='shop_coupon');
    $c = new WC_Coupon($id);
    ow_l_check($c->get_id()===$id && preg_match('/^ow-ledger-[a-z]$/D',$c->get_code()));
    return $c;
}
function ow_l_pid(): int {
    $id = (int)get_option('ow_ledger_product');
    ow_l_check($id>0 && wc_get_product_id_by_sku('OW-LEDGER-01')===$id);
    return $id;
}
function ow_l_save(): array {
    $manager = get_user_by('login','lead-manager');
    ow_l_check($manager && user_can($manager,'manage_woocommerce'));
    wp_set_current_user($manager->ID);
    [$fresh,$code,$type,$amount,$minimum,$limit,$fee,$public,$campaign] = json_decode(
        file_get_contents(getenv('OW_LAB').'/ledger-local.json'),true,8,JSON_THROW_ON_ERROR);
    ow_l_check(is_bool($fresh) && preg_match('/^ow-ledger-[a-z]$/D',$code)
        && in_array($type,['fixed_cart','fixed_product','percent'],true)
        && is_int($amount) && $amount>0 && $amount<=($type==='percent'?50:100000)
        && in_array($minimum,[0,130000,250000],true) && in_array($limit,[0,1,2],true)
        && in_array($fee,[1000,4000,7000],true) && is_bool($public)
        && preg_match('/^R[1-9]$/D',$campaign));
    if (!get_option('ow_ledger_product')) {
        ow_l_check($fresh && !wc_get_product_id_by_sku('OW-LEDGER-01'));
        $p = new WC_Product_Simple();
        $p->set_sku('OW-LEDGER-01');
        $p->set_name('Sample ledger');
        $p->set_status('publish');
        $p->set_tax_status('none');
        $p->set_regular_price('120000');
        $p->set_price('120000');
        update_option('ow_ledger_product',$p->save(),false);
    }
    if ($fresh) {
        if (get_option('ow_ledger_coupon')) {
            $old=ow_l_coupon();
            $old->set_status('draft');
            $old->save();
        }
        ow_l_check(!wc_get_coupon_id_by_code($code));
        $c=new WC_Coupon();
    } else {
        $c=ow_l_coupon();
    }
    $c->set_code($code);
    $c->set_discount_type($type);
    $c->set_product_ids([ow_l_pid()]);
    $c->set_amount((string)$amount);
    $c->set_minimum_amount((string)$minimum);
    $c->set_limit_usage_to_x_items($limit);
    $c->set_status($public?'publish':'draft');
    $c->update_meta_data('_ow_ledger_campaign',$campaign);
    $id=$c->save();
    ow_l_check($id>0);
    update_option('ow_ledger_coupon',$id,false);
    $methods=get_option('ow_methods');
    update_option('woocommerce_flat_rate_'.$methods['flat_rate'].'_settings',[
        'title'=>'Fixed','cost'=>(string)$fee,'tax_status'=>'none','type'=>'order'
    ]);
    WC_Cache_Helper::get_transient_version('shipping',true);
    return ['id'=>$id,'at'=>ow_l_now()];
}
function ow_l_read(): array {
    $c=ow_l_coupon();
    $method=get_option('ow_methods')['flat_rate'];
    $fee=get_option('woocommerce_flat_rate_'.$method.'_settings')['cost'];
    $p=wc_get_product(ow_l_pid());
    ow_l_check($p instanceof WC_Product_Simple && $p->get_price()==='120000'
        && array_map('intval',$c->get_product_ids())===[ow_l_pid()]);
    return [
        'id'=>$c->get_id(),'code'=>$c->get_code(),'kind'=>$c->get_discount_type(),
        'amount'=>(int)$c->get_amount(),'minimum'=>(int)$c->get_minimum_amount(),
        'limit'=>(int)$c->get_limit_usage_to_x_items(),'fee'=>(int)$fee,
        'public'=>$c->get_status()==='publish','campaign'=>$c->get_meta('_ow_ledger_campaign',true),
        'at'=>ow_l_now(),
    ];
}
function ow_l_cart(int $qty,string $code): array {
    $start=ow_l_now();
    $id=ow_l_pid();
    $nonce=null;
    $call=static function($path,$args=null) use (&$nonce) {
        $req=new WP_REST_Request($args===null?'GET':'POST','/wc/store/v1/cart'.$path);
        if ($args!==null) {
            ow_l_check(is_string($nonce) && $nonce!=='');
            $req->set_header('Nonce',$nonce);
            $req->set_header('Content-Type','application/json');
            $req->set_body(wp_json_encode($args));
        }
        $r=rest_do_request($req);
        $nonce=$r->get_headers()['Nonce']??null;
        ow_l_check(!get_current_user_id() && WC()->customer->get_id()===0);
        $body=json_decode(wp_json_encode($r->get_data()),true,64,JSON_THROW_ON_ERROR);
        if ($path==='/apply-coupon' && $r->get_status()===400) {
            ow_l_check($body['code']==='woocommerce_rest_cart_coupon_error');
            return null;
        }
        ow_l_check(in_array($r->get_status(),[200,201],true) && empty($body['errors']));
        return $body;
    };
    try {
        $initial=$call('');
        ow_l_check($initial['items']===[] && $initial['coupons']===[]);
        $addr=['country'=>'KR','postcode'=>'63122','city'=>'','state'=>''];
        $call('/update-customer',['billing_address'=>$addr,'shipping_address'=>$addr]);
        $basket=$call('/add-item',['id'=>$id,'quantity'=>$qty]);
        ow_l_check($basket['coupons']===[] && $basket['items_count']===$qty);
        $plain=(int)$basket['totals']['total_price'];
        $cart=$call('/apply-coupon',['code'=>$code]);
        $ok=$cart!==null;
        if (!$ok) $cart=$call('');
        ow_l_check($cart['items_count']===$qty && count($cart['items'])===1
            && array_column($cart['coupons'],'code')===($ok?[$code]:[])
            && $cart['needs_shipping'] && $cart['has_calculated_shipping'] && count($cart['shipping_rates'])===1);
        $package=$cart['shipping_rates'][0];
        $rates=array_values(array_filter($package['shipping_rates'],static fn($r)=>$r['selected']===true));
        $t=$cart['totals'];
        $item=$cart['items'][0];
        ow_l_check($item['id']===$id && $item['sku']==='OW-LEDGER-01' && $item['quantity']===$qty
            && $package['destination']['country']==='KR' && $package['destination']['postcode']==='63122'
            && count($rates)===1 && $rates[0]['method_id']==='flat_rate' && $rates[0]['price']===$t['total_shipping']
            && $t['currency_code']==='KRW' && $t['currency_minor_unit']===0 && $t['total_tax']==='0'
            && $t['total_fees']==='0' && $item['totals']['line_subtotal']===(string)(120000*$qty));
        $discount=(int)$t['total_discount'];
        $fee=(int)$t['total_shipping'];
        $total=(int)$t['total_price'];
        ow_l_check($item['totals']['line_total']===(string)(120000*$qty-$discount)
            && $total===120000*$qty-$discount+$fee && $plain===120000*$qty+$fee);
        $end=ow_l_now();
        return compact('qty','code','start','end','ok','plain','discount','fee','total');
    } finally {
        WC()->session->destroy_session();
    }
}
function ow_l_run(string $op): array {
    if ($op==='read') return ow_l_read();
    if ($op==='edit') return ow_l_save();
    ow_l_check(preg_match('/^cart ([1-4]) (ow-ledger-[a-z])$/D',$op,$m));
    return ow_l_cart((int)$m[1],$m[2]);
}

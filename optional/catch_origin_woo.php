<?php
// WP-CLI only. All coupon and product operations are scoped to these new synthetic records.
if (PHP_SAPI !== 'cli' || !defined('WP_CLI') || !WP_CLI || !defined('OFFERWATCH_CHANGES')
    || WP_HOME !== 'http://offerwatch.invalid' || DB_HOST !== 'localhost:'.getenv('OW_LAB').'/store.sock'
    || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
    || 'local' !== wp_get_environment_type() || get_current_user_id() || $_POST || $_GET || $_COOKIE
    || !preg_match('~^/tmp/ow-wc-[A-Za-z0-9_-]+$~D', getenv('OW_LAB'))
    || getcwd() !== getenv('OW_LAB').'/wordpress' || time() >= OFFERWATCH_CHANGES['until']
    || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0
    || !WC()->cart->is_empty() || WC()->session->has_session()) exit(2);

function origin_need($ok): void {
    if (!$ok) throw new RuntimeException();
}

function origin_now(): int {
    return (int)floor(microtime(true)*1000);
}

function origin_sku(int $i): string {
    origin_need($i >= 0 && $i < 100);
    return sprintf('OW-ORIGIN-%02d',$i);
}

function origin_seed(): array {
    origin_need(!get_option('ow_origin_id'));
    $ids = get_option('ow_origin_products',[]);
    $limit = count($ids)+20;
    origin_need($limit<=100);
    for ($i=count($ids); $i<$limit; $i++) {
        $sku = origin_sku($i);
        origin_need(!wc_get_product_id_by_sku($sku));
        $p = new WC_Product_Simple();
        $p->set_sku($sku);
        $p->set_name('Synthetic '.$sku);
        $p->set_status('publish');
        $p->set_tax_status('none');
        $p->set_regular_price('120000');
        $p->set_price('120000');
        $ids[] = $p->save();
    }
    origin_need(count(array_unique($ids))===$limit && min($ids)>0);
    update_option('ow_origin_products',$ids,false);
    return $ids;
}

function origin_current(): WC_Coupon {
    $id = (int)get_option('ow_origin_id');
    origin_need($id > 0 && get_post_type($id)==='shop_coupon');
    $c = new WC_Coupon($id);
    origin_need($c->get_id()===$id && $c->get_discount_type()==='fixed_product'
        && in_array($c->get_code(),['ow-origin-a','ow-origin-b','ow-origin-c'],true));
    return $c;
}

function origin_save(string $op): array {
    $manager = get_user_by('login','lead-manager');
    origin_need($manager && user_can($manager,'manage_woocommerce'));
    wp_set_current_user($manager->ID);
    if ($op==='seed') return origin_seed();
    $prior = (int)get_option('ow_origin_id');
    $removed = null;
    if ($op==='init') {
        $ids = get_option('ow_origin_products');
        origin_need(count($ids)===100 && !$prior);
        foreach (['ow-origin-a','ow-origin-b','ow-origin-c'] as $code) {
            origin_need(!wc_get_coupon_id_by_code($code));
        }
        $coupon = new WC_Coupon();
        $coupon->set_code('ow-origin-a');
        $coupon->set_discount_type('fixed_product');
        $coupon->set_product_ids($ids);
        $coupon->set_date_expires(time()+1200);
        $coupon->set_amount('25000');
        $coupon->set_status('publish');
    } else {
        $coupon = origin_current();
        if ($op==='clone') {
            $coupon->set_status('draft');
            $coupon->save();
            $coupon = clone $coupon;
            $coupon->set_id(0);
            $coupon->set_code('ow-origin-c');
            $coupon->set_status('publish');
        } elseif (in_array($op,['recreate','minimum','expired','fee','over'],true)) {
            $removed = $coupon->get_id();
            $code = $coupon->get_code();
            $expires = $coupon->get_date_expires()->getTimestamp();
            $amount = $coupon->get_amount();
            origin_need($coupon->delete(true) && !get_post($removed));
            $coupon = new WC_Coupon();
            $coupon->set_status('publish');
            $coupon->set_code($code);
            $coupon->set_discount_type('fixed_product');
            $coupon->set_product_ids(get_option('ow_origin_products'));
            $coupon->set_date_expires(match ($op) {
                'expired'=>time()-120, 'fee'=>time()+1200, default=>$expires,
            });
            $coupon->set_amount(match ($op) {
                'fee'=>'25000','over'=>'23000',default=>$amount,
            });
            if ($op==='minimum') $coupon->set_minimum_amount('130000');
        } else {
            switch ($op) {
                case 'draft': $coupon->set_status('draft'); break;
                case 'resume': $coupon->set_status('publish'); break;
                case 'extend': $coupon->set_date_expires($coupon->get_date_expires()->getTimestamp()+600); break;
                case 'adjust': $coupon->set_amount('24000'); break;
                case 'rename': $coupon->set_code('ow-origin-b'); break;
                case 'remove':
                    $coupon->set_minimum_amount('0');
                    $coupon->set_product_ids(array_slice(get_option('ow_origin_products'),0,99));
                    break;
                case 'restore': $coupon->set_product_ids(get_option('ow_origin_products')); break;
                default: throw new RuntimeException();
            }
        }
    }
    if (in_array($op,['init','fee','over'],true)) {
        $methods = get_option('ow_methods');
        update_option('woocommerce_flat_rate_'.$methods['flat_rate'].'_settings',[
            'title'=>'Fixed','cost'=>$op==='fee'?'7000':'4000','tax_status'=>'none','type'=>'order'
        ]);
        WC_Cache_Helper::get_transient_version('shipping',true);
    }
    $id = $coupon->save();
    origin_need($id > 0);
    // A separate counterfactual. Only the assisted arm receives these annotations.
    if ($op==='resume' || $op==='clone') {
        $coupon->update_meta_data('_ow_origin_review',[
            'from'=>$prior, 'to'=>$id, 'action'=>$op==='resume'?'new':'carry'
        ]);
        origin_need($coupon->save()===$id);
    }
    update_option('ow_origin_id',$id,false);
    return ['id'=>$id,'removed'=>$removed,'at'=>origin_now()];
}

function origin_read(): array {
    // The manager has enrolled exactly one public synthetic promotion for local observation.
    $c = origin_current();
    $links = [];
    foreach ($c->get_product_ids() as $id) {
        $p = wc_get_product($id);
        origin_need($p instanceof WC_Product_Simple && $p->get_price()==='120000');
        $links[] = [(int)$id,$p->get_sku()];
    }
    return [
        'id'=>$c->get_id(), 'code'=>$c->get_code(), 'status'=>$c->get_status(),
        'by_code'=>(int)wc_get_coupon_id_by_code($c->get_code()),
        'type'=>$c->get_discount_type(), 'minimum'=>(int)$c->get_minimum_amount(),
        'review'=>$c->get_meta('_ow_origin_review',true),
        'amount'=>(int)$c->get_amount(), 'until'=>$c->get_date_expires()->getTimestamp(),
        'links'=>$links, 'at'=>origin_now()
    ];
}

function origin_cart(string $sku,string $code): array {
    $at = origin_now();
    $id = wc_get_product_id_by_sku($sku);
    origin_need($id && in_array($code,['ow-origin-a','ow-origin-b','ow-origin-c'],true));
    $nonce = null;
    $call = static function ($path,$data=null) use (&$nonce) {
        $req = new WP_REST_Request($data===null?'GET':'POST','/wc/store/v1/cart'.$path);
        if ($data!==null) {
            origin_need(is_string($nonce) && $nonce!=='');
            $req->set_header('Nonce',$nonce);
            $req->set_header('Content-Type','application/json');
            $req->set_body(wp_json_encode($data));
        }
        $r = rest_do_request($req);
        $nonce = $r->get_headers()['Nonce']??null;
        origin_need(!get_current_user_id() && WC()->customer->get_id()===0);
        $body = json_decode(wp_json_encode($r->get_data()),true,64,JSON_THROW_ON_ERROR);
        if ($path==='/apply-coupon' && $r->get_status()===400) {
            origin_need($body['code']==='woocommerce_rest_cart_coupon_error');
            return null;
        }
        origin_need(in_array($r->get_status(),[200,201],true) && empty($body['errors']));
        return $body;
    };
    try {
        $empty = $call('');
        origin_need($empty['items']===[] && $empty['coupons']===[]);
        $addr = ['country'=>'KR','postcode'=>'63122','city'=>'','state'=>''];
        $call('/update-customer',['billing_address'=>$addr,'shipping_address'=>$addr]);
        $before = $call('/add-item',['id'=>$id,'quantity'=>1]);
        origin_need($before['coupons']===[] && $before['items_count']===1);
        $plain = (int)$before['totals']['total_price'];
        $cart = $call('/apply-coupon',['code'=>$code]);
        $ok = $cart!==null;
        if (!$ok) $cart = $call('');
        origin_need($cart['items_count']===1 && count($cart['items'])===1
            && array_column($cart['coupons'],'code')===($ok?[$code]:[])
            && $cart['needs_shipping'] && $cart['has_calculated_shipping'] && count($cart['shipping_rates'])===1);
        $item = $cart['items'][0];
        $package = $cart['shipping_rates'][0];
        $rates = array_values(array_filter($package['shipping_rates'],static fn($r)=>$r['selected']===true));
        $t = $cart['totals'];
        origin_need($item['id']===$id && $item['sku']===$sku && $item['quantity']===1
            && $package['destination']['country']==='KR' && $package['destination']['postcode']==='63122'
            && count($rates)===1 && $rates[0]['method_id']==='flat_rate' && $rates[0]['price']===$t['total_shipping']
            && $t['currency_code']==='KRW' && $t['currency_minor_unit']===0 && $t['total_tax']==='0'
            && $t['total_fees']==='0' && $item['totals']['line_subtotal']==='120000');
        $discount = (int)$t['total_discount'];
        $fee = (int)$t['total_shipping'];
        $total = (int)$t['total_price'];
        origin_need($item['totals']['line_total']===(string)(120000-$discount)
            && $total===120000-$discount+$fee && $plain===120000+$fee);
        $end = origin_now();
        return compact('sku','id','code','at','end','ok','plain','discount','fee','total');
    } finally {
        WC()->session->destroy_session();
    }
}

function origin_run(string $op): array {
    if ($op==='read') return origin_read();
    if (preg_match('/^cart ([0-9]{2}) (ow-origin-[abc])$/D',$op,$m)) return origin_cart(origin_sku((int)$m[1]),$m[2]);
    return origin_save($op);
}

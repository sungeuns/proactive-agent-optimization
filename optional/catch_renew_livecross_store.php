<?php
// In the temporary CLI store only. The runner appends the existing guest-cart helper.
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();
if (PHP_SAPI !== 'cli' || $role !== 'livecross' || get_current_user_id() ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || wp_get_environment_type() !== 'local' ||
    get_option('active_plugins') !== ['woocommerce/woocommerce.php']) exit(1);

const LCS_SIZES = ['OW-Q'=>'queen','OW-S'=>'single'];
function lcs_setup(bool $reverse): array {
    shelf_need(shelf_counts() === [0,0,0] && !get_option('shelf_ids'));
    foreach ([
        'manage_stock'=>'yes','notify_no_stock_amount'=>'0','notify_low_stock'=>'no',
        'notify_no_stock'=>'no','default_country'=>'KR','hold_stock_minutes'=>'30',
        'currency'=>'KRW','price_num_decimals'=>'0','allowed_countries'=>'all',
        'ship_to_countries'=>'all','enable_shipping_calc'=>'yes','calc_taxes'=>'no',
        'default_customer_address'=>'base','coming_soon'=>'no','hide_out_of_stock_items'=>'no',
    ] as $key=>$value) update_option('woocommerce_'.$key,$value);
    $rates=[];
    foreach (['04524','63122'] as $zip) {
        $zone = new WC_Shipping_Zone();
        $zone->set_zone_name('Test '.$zip);
        $zone->add_location('KR','country');
        $zone->add_location($zip,'postcode');
        $zone->save();
        $instance = $zone->add_shipping_method('flat_rate');
        shelf_need($instance);
        $rates[$zip] = "woocommerce_flat_rate_{$instance}_settings";
    }
    shelf_need(add_option('shelf_rates',$rates));
    $p = new WC_Product_Variable();
    $p->set_status('publish');
    $p->set_name('Demo');
    $p->set_sku('OW-BED');
    $p->set_tax_status('none');
    $attr = new WC_Product_Attribute();
    $attr->set_name('size');
    $attr->set_visible(true);
    $attr->set_variation(true);
    $attr->set_options(array_values(LCS_SIZES));
    $p->set_attributes([$attr]);
    $ids=['OW-BED'=>$p->save()];
    foreach ($reverse ? array_reverse(LCS_SIZES) : LCS_SIZES as $sku=>$size) {
        $v = new WC_Product_Variation();
        $v->set_parent_id($ids['OW-BED']);
        $v->set_attributes(['size'=>$size]);
        $v->set_sku($sku);
        $v->set_status('publish');
        $v->set_regular_price('120000');
        $v->set_price('120000');
        $v->set_manage_stock(true);
        $v->set_stock_quantity(1);
        $v->set_stock_status('instock');
        $v->set_tax_status('none');
        $ids[$sku]=$v->save();
    }
    WC_Product_Variable::sync($ids['OW-BED']);
    shelf_need(count(array_unique($ids)) === 3 && add_option('shelf_ids',$ids));
    $o = new WC_Order();
    $o->set_status('checkout-draft');
    $o->set_created_via('livecross');
    $o->set_currency('KRW');
    $o->save();
    shelf_need($o->add_product(wc_get_product($ids['OW-Q']),1)>0);
    shelf_need(add_option('livecross_draft',$o->save()));
    return $ids;
}

function lcs_release() {
    $o=wc_get_order(get_option('livecross_draft'));
    shelf_need($o && $o->get_created_via()==='livecross' && $o->has_status('checkout-draft') && !$o->get_customer_id());
    wc_release_stock_for_order($o);
    return $o;
}

function lcs_change(array $in): array {
    $ids=get_option('shelf_ids');
    $flag=$in['flag'];
    shelf_need(in_array($flag,['plain','held','out','fee','swap','freight'],true));
    $o=lcs_release();
    foreach (LCS_SIZES as $sku=>$size) {
        $v=wc_get_product($ids[$sku]);
        shelf_need($v->get_sku()===$sku && $v->get_parent_id()===$ids['OW-BED']);
        $price=$in['units'][$sku];
        shelf_need(is_int($price) && $price>=94000 && $price<=97000);
        $v->set_sale_price((string)$price);
        $v->set_price((string)$price);
        $v->set_attributes(['size'=>($flag==='swap' ? ($size==='single'?'queen':'single') : $size)]);
        $available=$sku!=='OW-Q' || $flag!=='out';
        $v->set_stock_quantity((int)$available);
        $v->set_stock_status($available?'instock':'outofstock');
        $v->save();
    }
    WC_Product_Variable::sync($ids['OW-BED']);
    wc_delete_product_transients($ids['OW-BED']);
    foreach (get_option('shelf_rates') as $zip=>$key) {
        $amount=($zip==='04524' && $flag!=='freight') ? '4000' : '4001';
        update_option($key,['title'=>'Flat','cost'=>$amount,'tax_status'=>'none','type'=>'order']);
    }
    WC_Cache_Helper::get_transient_version('shipping',true);
    update_option('livecross_fee',(int)($flag==='fee'));
    if ($flag==='held') wc_reserve_stock_for_order($o);
    return ['counts'=>shelf_counts(),'at'=>shelf_now()];
}

function lcs_products(): array {
    $ids=get_option('shelf_ids');
    $api=$seller=$rates=[];
    foreach (get_option('shelf_rates') as $zip=>$key) $rates[$zip]=(int)get_option($key)['cost'];
    foreach ($ids as $sku=>$id) {
        $req=new WP_REST_Request('GET','/wc/store/v1/products/'.$id);
        $res=rest_do_request($req);
        shelf_need($res->get_status()===200);
        $row=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
        shelf_need($row['prices']['currency_code']==='KRW' && $row['prices']['currency_minor_unit']===0);
        $api[$sku]=array_intersect_key($row,array_flip(['id','parent','type','sku','variation','is_in_stock',
            'is_purchasable','is_on_backorder','variations']))+['unit'=>(int)$row['prices']['price']];
        if ($sku==='OW-BED') continue;
        $p=wc_get_product($id);
        $free=$p->get_stock_quantity() - wc_get_held_stock_quantity($p);
        $fee=$sku==='OW-Q'?(int)get_option('livecross_fee'):0;
        $match=$row['id']===$id && $row['parent']===$ids['OW-BED'] && $row['sku']===$sku &&
            $row['type']==='variation' && $row['variation']==='size: '.LCS_SIZES[$sku] &&
            $p->get_attributes()===['size'=>LCS_SIZES[$sku]];
        $ok=$match && $free>0 && $row['is_in_stock'] && $row['is_purchasable'] && !$row['is_on_backorder'];
        $quote=[];
        foreach ($rates as $zip=>$rate) $quote[$zip]=$ok ? (int)$p->get_price()+$rate+$fee : null;
        $seller[$sku]=compact('fee','match','free','quote');
    }
    return compact('api','rates','seller');
}

if ((int)get_option('livecross_fee')===1) {
    add_action('woocommerce_cart_calculate_fees',static function($cart) {
        foreach ($cart->get_cart() as $line) {
            if ($line['data']->get_sku()==='OW-Q') $cart->add_fee('Demo packing',1,false);
        }
    });
}
if ($input['op']==='close') {
    lcs_release()->delete(true);
    ow_reply(shelf_counts());
}
ow_reply(match($input['op']) {
    'setup'=>lcs_setup($input['reverse']),
    'publish'=>lcs_change($input),
    'read'=>lcs_products(),
    'cart'=>shelf_cart($input)
});

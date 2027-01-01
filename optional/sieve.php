<?php
// Injected only into a disposable local synthetic Gauge store.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !isset($role,$input)
    || !in_array($role,['sieve_update','sieve_terms','sieve_cart'],true) || !function_exists('gauge_rules')
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || wp_get_environment_type()!=='local'
    || get_current_user_id() || $_COOKIE) exit(1);
offerwatch_patch_guard();
offerwatch_meter_store();
$ids=array_slice(sparse_ids(),0,48,true);
if ($role==='sieve_update') {
    gauge_check(array_keys($input)===['units'] && array_keys($input['units'])===array_keys($ids));
    $changed=[];
    foreach ($ids as $sku=>$id) {
        $unit=$input['units'][$sku];
        $p=wc_get_product($id);
        gauge_check(is_int($unit) && $unit>=9500 && $unit<=9900 && $p && get_class($p)==='WC_Product_Simple'
            && $p->get_name()==='Synthetic '.$sku && $p->get_sku()===$sku && $p->get_regular_price()==='11000'
            && $p->get_status()==='publish' && $p->is_in_stock() && $p->is_on_sale());
        if ($p->get_price('edit')===(string)$unit) continue;
        $p->set_sale_price((string)$unit);
        $p->set_price((string)$unit);
        gauge_check($p->save()===$id);
        $changed[]=$sku;
    }
    ow_reply($changed);
}
gauge_check(is_bool($input['swap'])
    && in_array($input['scene'],['same','plus','minus','zone','class','single','patch','across','blend','pack','added','route','routeDrop'],true));
if ($role==='sieve_terms') {
    require_once dirname(__DIR__).'/tools/switch.php';
    gauge_check(array_keys($input)===['scene','swap']);
    $catalog=offerwatch_switch_read(array_values($ids));
    gauge_check($catalog['zones']===['default'=>[301,301,20000],63122=>[301,301,20000]]);
    $scene=$input['scene'];
    $swap=$input['swap'];
    $terms=[];
    foreach ($catalog['items'] as $i=>[$sku,$unit,$regular,$member]) {
        gauge_check($sku===sprintf('X%02d',$i) && $unit!==null && $regular==='11000' && $member===($i%2===(int)$swap));
        // Synthetic provider guarantees for this single unit and route only.
        $affected=match ($scene) {
            'same'=>false, 'class'=>$member, 'single'=>$i===($swap?24:23), 'patch'=>$i%5===2,
            'pack'=>$i%3===1, 'added'=>$i%4===1, 'route','routeDrop'=>$i%4===3,
            'plus','minus','zone','across','blend'=>true
        };
        $version=$affected?$scene:'base';
        $discount=in_array($version,['zone','class','single','patch','across','blend','routeDrop'],true);
        $terms[]=[$sku,(int)$unit,$discount?241:290,$discount?290:310,$version];
    }
    gauge_check(count($terms)===48 && !did_action('woocommerce_add_to_cart'));
    ow_reply($terms);
}
gauge_check(array_keys($input)===['scene','swap','items'] && is_array($input['items'])
    && array_is_list($input['items']) && $input['items'] && count($input['items'])<=48);
gauge_rules($input['scene'],$input['swap']);
wc_load_cart();
$wc=WC();
remove_action('shutdown',[$wc->customer,'save'],10);
$rows=$guests=[];
foreach ($input['items'] as $sku) {
    gauge_check(is_string($sku) && isset($ids[$sku]) && !isset($rows[$sku]));
    $wc->session->destroy_session();
    $wc->customer=new WC_Customer(0,true);
    $guest=$wc->session->get_customer_id();
    gauge_check($guest && !isset($guests[$guest]) && !$wc->customer->get_id() && !$wc->customer->get_shipping_postcode()
        && !$wc->session->get('cart') && !$wc->session->get('shipping_for_package_0')
        && !$wc->session->get('gauge_added') && !$wc->session->get('gauge_api')
        && !$wc->cart->get_cart() && !$wc->cart->get_fees() && !$wc->shipping()->get_packages());
    $guests[$guest]=true;
    $rows[$sku]=gauge_api('63122',$ids[$sku],$sku,gauge_won(wc_get_product($ids[$sku])->get_price()));
    gauge_check($wc->session->get_customer_id()===$guest);
}
$wc->session->destroy_session();
gauge_check(count($rows)===did_action('woocommerce_add_to_cart') && !$wc->cart->get_cart());
ow_reply($rows);

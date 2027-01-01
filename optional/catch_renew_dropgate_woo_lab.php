<?php
// Synthetic single-writer marker. A missing or odd marker cannot authenticate a receipt.
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();
function gate_assert($ok): void {
    if (!$ok) throw new RuntimeException('Unexpected isolated lab state at '.debug_backtrace(DEBUG_BACKTRACE_IGNORE_ARGS,1)[0]['line']);
}
function gate_now(): int { return (int)floor(microtime(true)*1000); }
gate_assert(PHP_SAPI==='cli' && WP_HTTP_BLOCK_EXTERNAL && DISABLE_WP_CRON && !WP_DEBUG
    && !get_current_user_id() && !wp_using_ext_object_cache() && wp_get_environment_type()==='local'
    && WC_VERSION==='11.4.1' && get_option('active_plugins')===['woocommerce/woocommerce.php']
    && !wc_shipping_enabled() && !wc_tax_enabled() && !wc_coupons_enabled() && !$_COOKIE
    && wc_get_price_decimals()===0 && get_woocommerce_currency()==='KRW');

function gate_marker(): int {
    global $wpdb;
    $v=$wpdb->get_var("SELECT option_value FROM {$wpdb->options} WHERE option_name='ow_gate_revision'");
    gate_assert(is_string($v) && preg_match('/^(0|[1-9][0-9]{0,8})$/D',$v));
    return (int)$v;
}
function gate_version(int $first): ?int {
    $last=gate_marker();
    return $first===$last && $first%2===0 ? intdiv($first,2) : null;
}
function gate_fee(): int {
    $f=get_option('ow_gate_fee');
    gate_assert(is_numeric($f) && (int)$f>=0 && (int)$f<=25000);
    return (int)$f;
}
add_action('woocommerce_cart_calculate_fees',static function($cart) {
    $fee=gate_fee();
    if ($fee>0 && !$cart->is_empty()) $cart->add_fee('Lab handling',$fee,false);
});
if ($role==='clerk' && $input['op']==='initialize') {
    gate_assert(add_option('ow_gate_revision','0','',false));
    gate_assert(add_option('ow_gate_fee','0','',false));
    ow_reply([gate_marker(),gate_fee()]);
}
if ($role==='clerk' && in_array($input['op'],['save','read'],true)) {
    $begin=gate_now();
    $pending=null;
    $marker=gate_marker();
    $id=wc_get_product_id_by_sku('OW-D');
    gate_assert($id===10);
    if ($input['op']==='save') {
        [$x,$n,$f,$lead]=$input['amount'];
        gate_assert($marker%2===0 && is_int($x) && $x>=95000 && $x<=120000
            && in_array($n,[0,1],true) && is_int($f) && $f>=0 && $f<=25000);
        gate_assert(is_int($lead) && $lead>=0 && $lead<=75);
        if ($lead>0) {
            $pending=gate_now();
            $pipe=fopen(__DIR__.'/pending','wb');
            $note=json_encode(['version'=>intdiv($marker,2)+1,'pending'=>$pending],JSON_THROW_ON_ERROR)."\n";
            gate_assert(fwrite($pipe,$note)===strlen($note));
            fclose($pipe);
            usleep($lead*1000);
        }
        $begin=gate_now();
        gate_assert(update_option('ow_gate_revision',(string)($marker+1),false));
        $p=wc_get_product($id);
        $p->set_regular_price((string)$x);
        $p->set_price((string)$x);
        $p->set_stock_quantity($n);
        $p->set_stock_status($n?'instock':'outofstock');
        // Fee-only changes do not force a product update.
        if ($p->get_changes()) gate_assert($p->save()===$id);
        if (gate_fee()!==$f) gate_assert(update_option('ow_gate_fee',(string)$f,false));
    }
    $q=wc_get_product($id);
    gate_assert($q && get_class($q)==='WC_Product_Simple' && $q->get_sku()==='OW-D'
        && $q->is_virtual() && !$q->needs_shipping() && $q->get_status()==='publish'
        && $q->get_tax_status()==='none' && $q->get_catalog_visibility()==='visible'
        && !$q->backorders_allowed() && $q->managing_stock() && !wc_get_held_stock_quantity($q));
    $price=(int)$q->get_price();
    $stock=$q->get_stock_quantity();
    $html=$q->get_price_html();
    $fee=gate_fee();
    if ($input['op']==='save') {
        gate_assert([$x,$n,$f]===[$price,$stock,$fee]);
        $marker+=2;
        gate_assert(update_option('ow_gate_revision',(string)$marker,false));
    }
    $version=gate_version($marker);
    if ($version!==null) gate_assert($q->get_regular_price()===(string)$price &&
        $q->get_sale_price()==='' && $q->is_in_stock()===(bool)$stock);
    ow_reply(compact('begin','price','stock','fee','html','version','pending')+['end'=>gate_now()]);
}

<?php
// Isolated, memory-only clock for a single serialized WooCommerce guest worker.
gate_assert($role==='loopquote' && gate_marker()===0 && gate_fee()===0 && $id===10);
function ow_period_active(array $period, int $at): bool {
    return $period['open'] <= $at && $at < $period['close'];
}
$period=null;
$applied=null;
$revision=0;
add_filter('woocommerce_product_get_price', static function($old,$product) use (&$applied) {
    return $applied && $product->get_id()===10 ? (string)$applied['price'] : $old;
}, 90, 2);
add_filter('woocommerce_product_get_stock_quantity', static function($old,$product) use (&$applied) {
    return $applied && $product->get_id()===10 ? $applied['stock'] : $old;
}, 90, 2);
add_filter('woocommerce_product_get_stock_status', static function($old,$product) use (&$applied) {
    return $applied && $product->get_id()===10 ? ($applied['stock']?'instock':'outofstock') : $old;
}, 90, 2);
add_action('woocommerce_cart_calculate_fees', static function($cart) use (&$applied) {
    if ($applied && $applied['fee'] && !$cart->is_empty()) {
        $cart->add_fee('Appointment handling',$applied['fee'],false);
    }
}, 90);
while (($line=fgets(STDIN))!==false) {
    [$op,$args]=json_decode($line,true,8,JSON_THROW_ON_ERROR);
    gate_assert(!$applied && !get_current_user_id() && !$_COOKIE);
    if ($op==='arm' || $op==='replace') {
        [$price,$stock,$fee,$delay,$duration]=$args;
        gate_assert(count($args)===5 && array_filter($args,'is_int')===$args);
        gate_assert(95000<=$price && $price<=120000 && in_array($stock,[0,1],true));
        gate_assert(0<=$fee && $fee<=25000);
        if ($op==='arm') {
            gate_assert(0<=$delay && $delay<=86400000 && 1<=$duration && $duration<=86400000);
        } else {
            gate_assert($period && 0<$delay && $delay<$duration && $duration<=100000000000000 && $duration-$delay<=86400000);
        }
        $product=wc_get_product($id);
        gate_assert($product->is_virtual() && $product->get_sku()==='OW-D' &&
            $product->get_stock_quantity()===1 && $product->is_in_stock() &&
            (int)$product->get_price()===120000 && !$product->backorders_allowed());
        $html=$product->get_price_html();
        $version=++$revision;
        $armed=ow_warm_now();
        $open=$op==='arm' ? $armed+$delay : $delay;
        $close=$op==='arm' ? $open+$duration : $duration;
        $period=compact('version','armed','open','close','price','stock','fee','html');
        gate_assert(!ow_period_active($period,$open-1) && ow_period_active($period,$open) &&
            ow_period_active($period,$close-1) && !ow_period_active($period,$close));
        $answer=$period;
    } else {
        gate_assert($op==='quote' && $args===null);
        $at=ow_warm_now();
        $applied=$period && ow_period_active($period,$at) ? $period : null;
        $answer=ow_warm_quote($id,$at);
        gate_assert($answer['version']===0 && $answer['begin']===$at);
        $answer['version']=$revision;
        $answer['at']=$at;
        $applied=null;
    }
    fwrite(STDOUT,json_encode($answer,JSON_THROW_ON_ERROR)."\n");
    fflush(STDOUT);
}
exit(0);

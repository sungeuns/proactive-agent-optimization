<?php
// Injected only within the private CLI server. The parent keeps its loopback, key and synthetic guest checks.
function pick_one(array $q): array {
    native_check($q[0]==='q2' && is_array($q[1]) && array_is_list($q[1]) && count($q[1])>0 && count($q[1])<=16);
    $prev='WX-117';
    $selected=null;
    $rank=PHP_INT_MAX;
    $seen=0;
    foreach ($q[1] as $sku) {
        native_check(is_string($sku) && preg_match('/^WX-1(0[1-9]|1[0-6])$/D',$sku) && strcmp($sku,$prev)<0);
        $prev=$sku;
        $p=wc_get_product(wc_get_product_id_by_sku($sku));
        native_check($p instanceof WC_Product_Simple && $p->get_sku()===$sku && $p->is_type('simple')
            && $p->get_status()==='publish' && $p->managing_stock() && $p->get_stock_quantity()===1
            && !$p->backorders_allowed() && !$p->is_sold_individually() && $p->is_on_sale());
        native_check($p->get_price()===(string)(95000-100*((int)substr($sku,3)-101)));
        if ($p->is_purchasable() && $p->is_in_stock() && wc_get_held_stock_quantity($p)===0) {
            $seen++;
            if ((int)$p->get_price()<$rank) {
                $selected=$sku;
                $rank=(int)$p->get_price();
            }
        }
    }
    native_check(native_now()<$q[6]);
    return [$selected,$seen];
}
try {
    $q=native_input();
    $status=408;
    $left=$q[6]-native_now();
    native_check($left>0 && $left<=10000);
    $status=502;
    [$winner,$seen]=pick_one($q);
    if ($winner===null) {
        $answer=['q2',null,$seen,native_now(),$q[5]];
    } else {
        try {
            $amounts=native_amounts($winner);
        } finally {
            if (WC()->session) WC()->session->destroy_session();
        }
        $answer=['q2',$winner,'KRW',...$amounts,true,native_now(),$q[5]];
    }
    $status=408;
    native_check(native_now()<$q[6]);
    $status=200;
    $result=$answer;
} catch (Throwable $e) {
    $result=['q2','hold'];
}
http_response_code($status);
echo wp_json_encode($result);
exit;

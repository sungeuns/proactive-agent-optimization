<?php
// Included only in the generated private WooCommerce fixture, after its guards.
shelf_need(PHP_SAPI==='cli' && WP_HTTP_BLOCK_EXTERNAL && !get_current_user_id() &&
    WP_HOME==='http://offerwatch.invalid' && !wp_using_ext_object_cache());

function rb_apply(array $args): void {
    shelf_need(in_array($args['rule'],['two','q1','s1','sum3','unknown'],true));
    rulebell_policy($args['rule']);
}

function rb_seller(array $ids): string {
    require_once '/lab/tools/offerwatch_renew_rulebell_woo.php';
    shelf_need(wp_cache_flush());
    $row=rulebell_read(wc_get_product($ids['OW-Q']),wc_get_product($ids['OW-S']));
    return json_encode($row,JSON_THROW_ON_ERROR);
}

function rb_cart(array $ids,array $args): array {
    // Preserve the partial cart as well as the requested basket's verdict.
    $result=tb_cart($ids,$args);
    $total=$args['unit']*array_sum($result['actual'])+$result['shipping'];
    shelf_need($result['total']===$total && $result['cart']===($result['valid']?$total:null));
    return $result;
}

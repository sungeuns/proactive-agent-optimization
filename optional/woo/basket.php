<?php
// This entrypoint exists only in a disposable CLI copy of the lab.
require_once __DIR__.'/patch.php';
require_once __DIR__.'/rest.php';
offerwatch_patch_guard();

function ow_single_quote(int $id, string $method): array {
    global $wpdb;
    if (!in_array($method, ['plain','use','first','undo'], true)
        || get_current_user_id() !== 0 || !WP_HTTP_BLOCK_EXTERNAL
        || wc_get_product_id_by_sku('UTC') !== $id) {
        throw new RuntimeException('Unexpected local quote');
    }
    $rows=[];
    $start=$wpdb->num_queries;
    add_filter('rest_request_after_callbacks', static function ($result,$handler,$req) use (&$rows, $id) {
        $path=$req->get_route();
        if (!str_starts_with($path, '/wc/store/v1/')) throw new RuntimeException('Unexpected root');
        $route=substr($path,strlen('/wc/store/v1/'));
        if ($route==='products/'.$id) $route='product';
        if (!in_array($route,['product','cart','cart/update-customer','cart/add-item','cart/apply-coupon','cart/remove-coupon'],true)
             || is_wp_error($result) || !in_array($result->get_status(),[200,201],true)) {
            throw new RuntimeException('Unsupported response');
        }
        $step=[$route,$req->get_method()];
        if (in_array($route,['cart/add-item','cart/apply-coupon','cart/remove-coupon'],true)) {
            $d=json_decode(wp_json_encode($result->get_data()),true,64,JSON_THROW_ON_ERROR);
            $used=$route==='cart/apply-coupon';
            $t=$d['totals'];
            if ($d['items_count']!==1 || count($d['items'])!==1 || $d['items'][0]['id']!==$id
                || $d['items'][0]['sku']!=='UTC' || $d['items'][0]['quantity']!==1
                || $d['shipping_address']['country']!=='KR' || $d['shipping_address']['postcode']!=='04524'
                || !$d['has_calculated_shipping'] || count($d['shipping_rates'])!==1
                || $t['currency_code']!=='KRW' || $t['currency_minor_unit']!==0
                || $t['total_tax']!=='0' || $t['total_discount']!==($used?'10000':'0')
                || !ctype_digit($t['total_price']) || !ctype_digit($t['total_shipping'])
                || array_column($d['coupons'],'code')!==($used?['save10']:[])) {
                throw new RuntimeException('Unusable intermediate cart');
            }
            $step[]=(int)$t['total_price'];
            $step[]=(int)$t['total_shipping'];
        }
        $rows[]=$step;
        return $result;
    },500,3);
    $quote=offerwatch_rest($id,['coupon'=>$method==='plain'?'':'save10','policy'=>$method]);
    if ($quote['status']!=='ready') throw new RuntimeException('Unusable final cart');
    return ['method'=>$method,'steps'=>$rows,'sql'=>$wpdb->num_queries-$start,'quote'=>$quote];
}

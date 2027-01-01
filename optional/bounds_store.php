<?php
// Exercise the public collection response in the disposable CLI store.
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
if (!WP_HTTP_BLOCK_EXTERNAL || get_current_user_id() !== 0 || !get_option('ow_methods')
    || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0
    || !in_array($input['panel'], ['A','B'], true)) {
    throw new RuntimeException('Unexpected store');
}
$ids = [];
$html = [];
foreach (range(0, 4) as $i) {
    $sku = $input['panel'].$i;
    $p = wc_get_product(wc_get_product_id_by_sku($sku));
    if (!$p || !$p->is_type('simple') || $p->get_sku() !== $sku || $p->get_status() !== 'publish') {
        throw new RuntimeException('Unexpected item');
    }
    $ids[] = $p->get_id();
    $html[$sku] = $p->get_price_html();
}
$fields = 'id,type,sku,prices,is_in_stock,is_purchasable,is_on_backorder,has_options,on_sale';
$route = '/wc/store/v1/products';
$_GET = ['include'=>implode(',', $ids), 'orderby'=>'include', 'per_page'=>'100', '_fields'=>$fields];
$_REQUEST = $_GET;
$_SERVER['QUERY_STRING'] = http_build_query($_GET);
$_SERVER['REQUEST_URI'] = '/wp-json'.$route.'?'.$_SERVER['QUERY_STRING'];
$meta = [];
add_filter('rest_pre_serve_request', static function($served, $response) use (&$meta) {
    $headers = $response->get_headers();
    $meta = [
        'status'=>$response->get_status(),
        'total'=>(int)($headers['X-WP-Total'] ?? -1),
        'pages'=>(int)($headers['X-WP-TotalPages'] ?? -1),
    ];
    return $served;
}, PHP_INT_MAX, 2);
if (!defined('REST_REQUEST')) define('REST_REQUEST', true);
ob_start();
rest_get_server()->serve_request($route);
$body = ob_get_clean();
if (get_current_user_id() !== 0) throw new RuntimeException('Expected guest');
ow_reply($meta + [
    'bytes'=>strlen($body), 'products'=>json_decode($body, true, 64, JSON_THROW_ON_ERROR),
    'html'=>$html,
]);

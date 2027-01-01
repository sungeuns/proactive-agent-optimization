<?php
// Only anonymous reads from the disposable store, with no externally reachable route.
if (PHP_SAPI !== 'cli' || $role !== 'rollcall_bulk' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type() !== 'local' || get_option('active_plugins') !== ['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
$answer=[];
foreach (['batch','spread'] as $mode) {
    $request=new WP_REST_Request('GET','/wc/store/v1/products');
    $params=['per_page'=>100,'_fields'=>'sku,on_sale'];
    if ($mode==='spread') $params['on_sale']='true';
    $request->set_query_params($params);
    $server=rest_get_server();
    $begin=(int)floor(microtime(true)*1000);
    $response=rest_do_request($request);
    if (200!==$response->get_status() || get_current_user_id()) exit(1);
    $before=wp_json_encode($response->get_data(),JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES|JSON_THROW_ON_ERROR);
    $response=apply_filters('rest_post_dispatch',$response,$server,$request);
    $rows=$response->get_data();
    foreach ($rows as $row) {
        if (count($row)!==2 || !is_string($row['sku']) || !is_bool($row['on_sale'])) exit(1);
    }
    $answer[$mode]=['begin'=>$begin,'finish'=>(int)floor(microtime(true)*1000),
        'rows'=>$rows,'before'=>strlen($before),'body'=>strlen(wp_json_encode($rows,JSON_THROW_ON_ERROR))];
}
ow_reply($answer);

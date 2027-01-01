<?php
// Invoked from launch.php only in a synthetic one-shot WordPress installation.
use Automattic\WooCommerce\GoogleListingsAndAds\Product\WCProductInputAdapter;
if (PHP_SAPI!=='cli' || $role!=='launch' || !defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || wp_get_environment_type()!=='local' || get_current_user_id()) exit(1);
offerwatch_patch_guard();
require_once getcwd().'/google-listings-and-ads/vendor/autoload.php';
$products=[];
$included=[];
foreach (['a','b','c','d','kr'] as $key) {
    $p=wc_get_product($input['ids'][$key]);
    if (!$p->is_type('simple') || $p->get_status()!=='publish') exit(1);
    $included[]=$p->get_id();
    $products[]=(new WCProductInputAdapter($p,'KR'))->get_product_input()->to_array();
}
$fields='id,permalink,sku,type,status,parent_id,catalog_visibility,regular_price,sale_price,date_on_sale_from_gmt,date_on_sale_to_gmt,stock_status,global_unique_id';
$path='/wc/v3/products';
$query=['include'=>implode(',',$included),'per_page'=>100,'_fields'=>$fields];
$request=new WP_REST_Request('GET',$path);
$request->set_query_params($query);
$guest=rest_do_request(clone $request)->get_status();
// Set the user context on an internal call. No application password or HTTP transport.
wp_set_current_user(1);
$permitted=current_user_can('manage_woocommerce') && current_user_can('edit_products');
if (!$permitted) exit(1);
$res=rest_filter_response_fields(rest_do_request($request),rest_get_server(),$request);
$status=$res->get_status();
$data=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
$audit=compact('path','query','guest','permitted','status');
if ($status!==200) ow_reply(['audit'=>$audit,'error'=>$data['code']??'unknown']);
$admin=array_map(static fn($p)=>array_intersect_key($p,array_flip(explode(',',$fields))),$data);
ow_reply(compact('products','admin','audit'));

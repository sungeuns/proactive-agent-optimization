<?php
// Local projection of one synthetic offer, never a Google sync or HTTP dispatch.
use Automattic\WooCommerce\GoogleListingsAndAds\Product\WCProductInputAdapter;
if (PHP_SAPI!=='cli' || $role!=='launch_store' || !defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || wp_get_environment_type()!=='local' || get_current_user_id() ||
    get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
require_once getcwd().'/google-listings-and-ads/vendor/autoload.php';
$_SERVER['HTTPS']='on';
$_SERVER['SERVER_PORT']='443';
$p=wc_get_product(11);
if (!$p || !$p->is_type('simple') || $p->get_sku()!=='LEAD-B' || get_woocommerce_currency()!=='KRW') exit(1);
$at=gmdate('Y-m-d\TH:i:s\Z');
$products=[(new WCProductInputAdapter($p,'KR'))->get_product_input()->to_array()];
$manager=get_user_by('login','lead-manager');
if (!$manager || !user_can($manager,'manage_woocommerce') || !user_can($manager,'edit_post',11)) exit(1);
wp_set_current_user($manager->ID);
$fields='id,permalink,sku,type,status,parent_id,catalog_visibility,regular_price,sale_price,date_on_sale_from_gmt,date_on_sale_to_gmt,stock_status,global_unique_id';
$req=new WP_REST_Request('GET','/wc/v3/products');
$req->set_query_params(['include'=>'11','per_page'=>1,'_fields'=>$fields]);
$res=rest_filter_response_fields(rest_do_request($req),rest_get_server(),$req);
$data=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
if ($res->get_status()!==200 || count($data)!==1 || $data[0]['id']!==11) exit(1);
$admin=[array_intersect_key($data[0],array_flip(explode(',',$fields)))];
if (count($admin[0])!==13) exit(1);
ow_reply(compact('products','admin','at'));

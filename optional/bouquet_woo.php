<?php
// CLI role loaded only by the disposable offline bootstrap.
if (PHP_SAPI!=='cli' || $role!=='bouquet_woo' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();

if ($input['op']==='activate') {
    require_once ABSPATH.'wp-admin/includes/plugin.php';
    update_option('woocommerce_coming_soon','no');
    foreach (['offerwatch-window','offerwatch-evening','offerwatch-evening-public','offerwatch-next'] as $slug) {
        if (is_wp_error(activate_plugin("$slug/$slug.php"))) exit(1);
    }
    ow_reply(['active'=>get_option('active_plugins')]);
}
if (!function_exists('OfferWatch\EveningPublic\evidence')) exit(1);
if ($input['op']==='change') {
    $u=get_user_by('login','local-operator');
    wp_set_current_user($u->ID);
    $start=time();
    $saved=[];
    foreach ($input['ids'] as $id) {
        $p=wc_get_product($id);
        if (!$p || !is_int($id) || $id<10 || $id>110 || $p->get_sku()!==sprintf('BQ-%03d',$id)) exit(1);
        switch ($input['action']) {
            case 'open':
                $p->set_sale_price((string)(97000+$id));
                $p->set_date_on_sale_from($start);
                $p->set_date_on_sale_to($start+3600);
                break;
            case 'retime':
                $p->set_date_on_sale_to($p->get_date_on_sale_to()->getTimestamp()+($id%2?300:-300));
                break;
            case 'move': $p->set_date_on_sale_from($start); break;
            case 'clear':
                $p->set_sale_price('');
                $p->set_date_on_sale_from(null);
                $p->set_date_on_sale_to(null);
                break;
            case 'future': $p->set_date_on_sale_from($start+300); break;
            case 'empty': $p->set_stock_status('outofstock'); break;
            case 'draft': $p->set_status('draft'); break;
            case 'hidden': $p->set_catalog_visibility('hidden'); break;
            case 'sku': $p->set_sku('BQ-REPLACED'); break;
            default: exit(1);
        }
        $saved[]=$p->save();
    }
    ow_reply(['start'=>$start,'saved'=>$saved,'done'=>time()]);
}
if ($input['op']!=='get') exit(1);
$mark=hrtime(true);
remove_action('parse_request','rest_api_loaded');
$GLOBALS['wp']->parse_request();
$route=untrailingslashit($GLOBALS['wp']->query_vars['rest_route']??'');
if (!preg_match('~^/wc/store/v1/products(?:/[0-9]+)?$~D',$route)) exit(1);
define('REST_REQUEST',true);
$code=0;
$headers=[];
add_filter('rest_pre_serve_request',static function($done,$res) use (&$code,&$headers) {
    $code=$res->get_status();
    $headers=array_intersect_key($res->get_headers(),array_flip(['X-WP-Total','X-WP-TotalPages','Cache-Control']));
    return $done;
},PHP_INT_MAX,2);
ob_start();
rest_get_server()->serve_request($route);
$raw=ob_get_clean();
$elapsed=intdiv(hrtime(true)-$mark,1000);
if (!$code || get_current_user_id()!==0) exit(1);
ow_reply(['status'=>$code,'headers'=>$headers,'server_us'=>$elapsed,'bytes'=>strlen($raw),'body'=>$raw]);

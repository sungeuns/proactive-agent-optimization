<?php
// Isolated WordPress installation only. Observe the original uncompressed REST body.
if (PHP_SAPI!=='cli' || $role!=='board' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()) exit(1);
require_once __DIR__.'/woo/patch.php';
require_once __DIR__.'/woo/fixture.php';
offerwatch_patch_guard();

function board_product(int $n): WC_Product {
    $sku=sprintf('BOARD-%03d',$n);
    $p=wc_get_product(wc_get_product_id_by_sku($sku));
    if ($n<1 || $n>100 || !$p || $sku!==$p->get_sku() || !$p->is_type('simple')
        || $p->get_regular_price()!==(string)(111000+$n)) exit(1);
    return $p;
}

if ($input['op']==='install') {
    require_once ABSPATH.'wp-admin/includes/plugin.php';
    $items=[];
    foreach (range(1,100) as $n) {
        $p=board_product($n);
        $items[$p->get_id()]=$p->get_sku();
    }
    update_option('woocommerce_coming_soon','no');
    $status=activate_plugin('offerwatch-delivery/offerwatch-delivery.php');
    if (is_wp_error($status)) exit(1);
    $approval=['items'=>$items,'profile'=>'KR-single-no-extras-v1','until'=>time()+3600];
    file_put_contents(getenv('OW_LAB').'/delivery.json',wp_json_encode($approval));
    ow_reply(['approval'=>$approval,'hash'=>hash_file('sha256',WP_PLUGIN_DIR.'/offerwatch-delivery/offerwatch-delivery.php')]);
}
if (!function_exists('OfferWatch\\Delivery\\estimate') || !defined('OFFERWATCH_DELIVERY')) exit(1);
if ($input['op']==='change') {
    $phase=$input['phase'];
    $from=time()-3;
    $end=OFFERWATCH_DELIVERY['until']-300;
    $saved=[];
    if ($phase==='sparse' || $phase==='broad') {
        $prices=[95000,96000,97000];
        $pattern=[94000,96000,96001,96500,97000,97001,98500,99999,100000,100001];
        foreach (($phase==='sparse'?range(1,3):range(4,100)) as $i) {
            $p=board_product($i);
            $p->set_sale_price((string)($i<=3?$prices[$i-1]:$pattern[($i-4)%10]));
            $p->set_date_on_sale_from($from);
            $p->set_date_on_sale_to($end);
            $saved[]=$p->save();
        }
    } elseif ($phase==='shipping') {
        ow_terms(['threshold'=>100000,'cost'=>3000]);
    } elseif ($phase==='stock') {
        foreach ([1,3,9] as $n) {
            $p=board_product($n);
            $p->set_stock_status('outofstock');
            $saved[]=$p->save();
        }
    } elseif ($phase==='closing') {
        $end=time()+9;
        foreach ([2,4,6,12] as $n) {
            $p=board_product($n);
            $p->set_date_on_sale_to($end);
            $saved[]=$p->save();
        }
    } else exit(1);
    ow_reply(['saved'=>$saved,'from'=>$from,'end'=>$end,'at'=>time()]);
}
if ($input['op']!=='get') exit(1);
$mark=hrtime(true);
global $wpdb;
$before=$wpdb->num_queries;
remove_action('parse_request','rest_api_loaded');
$GLOBALS['wp']->parse_request();
$route=untrailingslashit($GLOBALS['wp']->query_vars['rest_route']??'');
if (!preg_match('~^/wc/store/v1/products(?:/[0-9]+)?$~D',$route)) exit(1);
define('REST_REQUEST',true);
$code=0;
add_filter('rest_pre_serve_request',static function($done,$res) use (&$code) {
    $code=$res->get_status();
    return $done;
},PHP_INT_MAX,2);
ob_start();
rest_get_server()->serve_request($route);
$raw=ob_get_clean();
$elapsed=intdiv(hrtime(true)-$mark,1000);
if ($code!==200 || get_current_user_id()!==0) throw new RuntimeException('Unexpected guest response '.$code);
ow_reply(['queries'=>$wpdb->num_queries-$before,'server_us'=>$elapsed,'bytes'=>strlen($raw),'body'=>$raw]);

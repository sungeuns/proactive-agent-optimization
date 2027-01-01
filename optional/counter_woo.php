<?php
// One temporary guest front-controller request. Do not bypass the installed theme.
if (PHP_SAPI!=='cli' || $role!=='counter_woo' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type()!=='local' || get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
$counter_id=$input['id'];
if (!is_int($counter_id) || $counter_id<10 || $counter_id>14) exit(1);
if (array_key_exists('directory',$input)) {
    $counter_dir=$input['directory'];
    if (!is_string($counter_dir) || !str_starts_with($counter_dir,'/tmp/') ||
        realpath($counter_dir)!==$counter_dir || !is_dir($counter_dir)) exit(1);
    define('OFFERWATCH_COUNTER_DIRECTORY',$input['directory']);
    require __DIR__.'/../woocommerce/offerwatch-counter/offerwatch-counter.php';
}
$counter_url=get_permalink($counter_id);
if (!str_starts_with($counter_url,WP_HOME.'/?')) exit(1);
$_SERVER['REQUEST_URI']=substr($counter_url,strlen(WP_HOME));
$_SERVER['QUERY_STRING']=wp_parse_url($counter_url,PHP_URL_QUERY);
parse_str($_SERVER['QUERY_STRING'],$_GET);
$_REQUEST=$_GET;
add_filter('wp_using_themes','__return_true');
$counter_template=null;
$counter_parts=[];
add_action('wp_before_include_template',static function($file) use (&$counter_template) {
    $counter_template=basename($file);
});
add_action('woocommerce_before_template_part',static function($part) use (&$counter_parts) {
    $counter_parts[]=$part;
});
wp();
if (!is_product() || is_404() || get_queried_object_id()!==$counter_id) exit(1);
ob_start();
require ABSPATH.WPINC.'/template-loader.php';
$counter_html=ob_get_clean();
if (!$counter_template || !str_contains($counter_html,'</html>') || get_current_user_id()) exit(1);
ow_reply(['theme'=>wp_get_theme()->get_stylesheet(),'template'=>$counter_template,
    'parts'=>array_values(array_unique($counter_parts)),
    'summary_calls'=>did_action('woocommerce_single_product_summary'),
    'sku'=>wc_get_product($counter_id)->get_sku(),'bytes'=>strlen($counter_html),'html'=>$counter_html]);

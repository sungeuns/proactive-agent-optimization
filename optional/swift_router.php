<?php
// Private PHP built-in server, started only for the synthetic WooCommerce lab.
$dir=getenv('OW_LAB');
$key=getenv('OW_LAB_KEY');
$uri=$_SERVER['REQUEST_URI']??'';
$verb=$_SERVER['REQUEST_METHOD']??'';
$prefix='/wp-json/wc/store/v1/';
$reads=[$prefix.'products/11',$prefix.'cart','/html/11'];
$writes=[$prefix.'cart/update-customer',$prefix.'cart/add-item',$prefix.'batch'];
if (PHP_SAPI!=='cli-server' || !$dir || !$key || defined('ABSPATH')
    || !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_\-]+$~D',$dir)
    || !is_file("$dir/wordpress/wp-settings.php") || is_file("$dir/wordpress/wp-config.php")
    || !getenv('OW_DB_PASS') || !getenv('OW_SALT') || !is_file("$dir/swift-cart.php")
    || $_SERVER['REMOTE_ADDR']!=='127.0.0.1' || $_SERVER['HTTP_HOST']!=='offerwatch.invalid'
    || !hash_equals($key,$_SERVER['HTTP_X_OW_LAB']??'')
    || !in_array($uri,$verb==='GET'?$reads:($verb==='POST'?$writes:[]),true)) {
    http_response_code(404);
    exit;
}
function swift_cpu(): int {
    $r=getrusage();
    return 1000000*($r['ru_utime.tv_sec']+$r['ru_stime.tv_sec'])+$r['ru_utime.tv_usec']+$r['ru_stime.tv_usec'];
}
$before=swift_cpu();
$_SERVER['HTTPS']='on';
$_SERVER['SERVER_PORT']='443';
define('ABSPATH', "$dir/wordpress/");
define('DB_NAME','offerwatch');
define('DB_USER','observer');
define('DB_PASSWORD',getenv('OW_DB_PASS'));
define('DB_HOST',"localhost:$dir/store.sock");
define('DB_CHARSET','utf8mb4');
define('DB_COLLATE','');
$table_prefix='ow_';
foreach (['AUTH','SECURE_AUTH','LOGGED_IN','NONCE'] as $type) {
    foreach (['KEY','SALT'] as $what) define($type.'_'.$what,hash('sha512',getenv('OW_SALT').$type.$what));
}
define('WP_HOME','http://offerwatch.invalid');
define('WP_SITEURL',WP_HOME);
define('WP_ENVIRONMENT_TYPE','local');
define('WP_HTTP_BLOCK_EXTERNAL',true);
define('DISALLOW_FILE_MODS',true);
define('DISABLE_WP_CRON',true);
define('AUTOMATIC_UPDATER_DISABLED',true);
define('WP_DEBUG',false);
define('WP_TEMP_DIR',$dir);
define('WP_USE_THEMES',false);
define('OFFERWATCH_AGENDA',[11]);
foreach (['pre_wp_mail'=>static fn()=>true,
          'pre_http_request'=>static fn()=>new WP_Error('offline','Local lab')] as $hook=>$fn) {
    $GLOBALS['wp_filter'][$hook][PHP_INT_MAX][]=['function'=>$fn,'accepted_args'=>0];
}
$GLOBALS['wp_filter']['muplugins_loaded'][12][]=['function'=>static function() use ($dir) {
    require $dir.'/swift-cart.php';
},'accepted_args'=>0];
require ABSPATH.'wp-settings.php';
if (get_current_user_id() || !defined('WC_VERSION') || WC_VERSION!=='11.4.1'
    || !did_action('wp_loaded') || get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
$calls=0;
add_filter('rest_request_after_callbacks',static function ($result) use (&$calls) {
    ++$calls;
    return $result;
},500);
register_shutdown_function(static function () use ($before,&$calls) {
    global $wpdb;
    // Parent pipe, separate from the HTTP body. No cart data or credentials.
    file_put_contents('php://stdout',json_encode(['status'=>http_response_code()?:200,'sql'=>$wpdb->num_queries,
        'cpu_us'=>swift_cpu()-$before,'callbacks'=>$calls])."\n");
});
if ($uri==='/html/11') {
    global $product;
    $product=wc_get_product(11);
    if (!$product || $product->get_sku()!=='LEAD-B') exit(1);
    header('Content-Type: text/html; charset=utf-8');
    woocommerce_template_single_price();
    exit;
}
$GLOBALS['wp']->query_vars['rest_route']=substr($uri,strlen('/wp-json'));
rest_api_loaded();

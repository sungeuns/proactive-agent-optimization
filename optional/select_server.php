<?php
// A tiny loopback-only front controller for three demo products. Never boot an existing site.
$dir = getenv('OW_LAB');
$auth = getenv('OW_LOCAL_KEY');
if (PHP_SAPI !== 'cli-server' || defined('ABSPATH') || !$dir || !$auth ||
    !preg_match('~^/tmp/ow-wc-[A-Za-z0-9_-]+$~D', $dir) ||
    !is_file("$dir/wordpress/wp-settings.php") || is_file("$dir/wordpress/wp-config.php") ||
    !getenv('OW_DB_PASS') || !getenv('OW_SALT') ||
    ($_SERVER['REMOTE_ADDR'] ?? '') !== '127.0.0.1' ||
    ($_SERVER['HTTP_HOST'] ?? '') !== 'offerwatch.invalid' ||
    !hash_equals($auth, $_SERVER['HTTP_X_OW_LOCAL'] ?? '') ||
    isset($_SERVER['HTTP_COOKIE']) || isset($_SERVER['HTTP_AUTHORIZATION'])) {
    http_response_code(403);
    exit;
}
unset($_SERVER['HTTP_X_OW_LOCAL']);
$path = $_SERVER['REQUEST_URI'];
$allowed = [
    'GET'=>['/wp-json/wc/store/v1/cart',
        '/wp-json/wc/store/v1/products?include=10,11,12&per_page=3&_fields=id,sku,on_sale,prices,extensions',
        '/wp-json/wc/store/v1/products?include=10,11,12&per_page=3&_fields=id,sku,on_sale,prices,price_html,extensions'],
    'POST'=>['/wp-json/wc/store/v1/cart/add-item','/wp-json/wc/store/v1/cart/update-customer']
];
if (!in_array($path, $allowed[$_SERVER['REQUEST_METHOD']] ?? [], true) ||
    (int)($_SERVER['CONTENT_LENGTH'] ?? 0)>1024) {
    http_response_code(404);
    exit;
}
define('ABSPATH', "$dir/wordpress/");
define('DB_NAME', 'offerwatch');
define('DB_USER','observer');
define('DB_PASSWORD', getenv('OW_DB_PASS'));
define('DB_HOST',"localhost:$dir/store.sock");
define('DB_CHARSET','utf8mb4');
define('DB_COLLATE','');
$table_prefix = 'ow_';
foreach (['AUTH','SECURE_AUTH','LOGGED_IN','NONCE'] as $type) {
    foreach (['KEY','SALT'] as $item) define($type.'_'.$item,hash('sha512',getenv('OW_SALT').$type.$item));
}
define('WP_HOME','https://offerwatch.invalid');
define('WP_SITEURL',WP_HOME);
define('WP_ENVIRONMENT_TYPE','local');
define('WP_HTTP_BLOCK_EXTERNAL',true);
define('DISALLOW_FILE_MODS',true);
define('DISABLE_WP_CRON',true);
define('AUTOMATIC_UPDATER_DISABLED',true);
define('WP_USE_THEMES',false);
define('WP_TEMP_DIR',$dir);
define('OFFERWATCH_NEXT',[10,11,12]);
define('OFFERWATCH_PACKING',[10,11,12]);
$_SERVER['HTTPS']='on';
$_SERVER['SERVER_PORT']='443';
$_SERVER['SERVER_NAME']='offerwatch.invalid';
$_SERVER['PHP_SELF']=$_SERVER['SCRIPT_NAME']='/index.php';
foreach (['pre_wp_mail'=>static fn()=>true,
          'pre_http_request'=>static fn()=>new WP_Error('offline','No remote calls in lab')] as $hook=>$fn) {
    $GLOBALS['wp_filter'][$hook][PHP_INT_MAX][]=['function'=>$fn,'accepted_args'=>0];
}
$GLOBALS['wp_filter']['muplugins_loaded'][11][]=['function'=>static function() use ($dir) {
    $mode = getenv('OW_EXPERIMENT');
    if (!in_array($mode,['off','packing','select'],true)) exit(1);
    foreach (['next','sprint',$mode] as $plugin) {
        if ($plugin !== 'off') require "$dir/trial/offerwatch-$plugin/offerwatch-$plugin.php";
    }
},'accepted_args'=>0];
require ABSPATH.'wp-settings.php';
if (!defined('WC_VERSION') || WC_VERSION!=='11.4.1' || $wp_version!=='7.2' || get_current_user_id() ||
    !did_action('woocommerce_init') || get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
require __DIR__.'/select_fees.php';
if (is_file("$dir/withheld")) {
    add_filter('offerwatch_packing_krw', static function($fee,$product) {
        return $product->get_id()===10 ? null : $fee;
    }, 20, 2);
}
define('REST_REQUEST',true);
rest_get_server()->serve_request(substr(explode('?',$path,2)[0],strlen('/wp-json')));

<?php
// Restricted HTTP router for a fresh, isolated local fixture. No endpoint changes.
$dir = getenv('OW_LAB');
$key = getenv('OW_LAB_KEY');
$prefix = '/wp-json/wc/store/v1/';
function ow_projection_path(string $request): string {
    $parts = explode('?', $request, 2);
    if (isset($parts[1]) && !preg_match('/^_fields=[a-z_,.]{1,512}$/D',$parts[1])) {
        http_response_code(400);
        exit;
    }
    return $parts[0];
}
$uri = ow_projection_path($_SERVER['REQUEST_URI'] ?? '');
$path = substr($uri, strlen($prefix));
$writes = ['cart/update-customer','cart/add-item','cart/apply-coupon'];
$allowed = $_SERVER['REQUEST_METHOD'] === 'GET' ? ['cart','products/'.getenv('OW_LAB_ITEM')] :
    ($_SERVER['REQUEST_METHOD'] === 'POST' ? [...$writes,'batch'] : []);
if (PHP_SAPI !== 'cli-server' || !$dir || !$key || defined('ABSPATH')
    || !preg_match('~/tmp/ow-wc-[a-zA-Z0-9_\-]+$~D', $dir)
    || !is_file("$dir/wordpress/wp-settings.php") || is_file("$dir/wordpress/wp-config.php")
    || !getenv('OW_DB_PASS') || !getenv('OW_SALT') || !getenv('OW_LAB_ITEM')
    || $_SERVER['REMOTE_ADDR'] !== '127.0.0.1'
    || !hash_equals($key, $_SERVER['HTTP_X_OW_LAB'] ?? '')
    || $uri !== $prefix.$path || !in_array($path,$allowed,true)) {
    http_response_code(404);
    exit;
}
if ($path === 'batch') {
    $body = json_decode(file_get_contents('php://input'),true,16,JSON_THROW_ON_ERROR);
    if (array_map('ow_projection_path',array_column($body['requests'],'path')) !== array_map(static fn($p)=>'/wc/store/v1/'.$p, $writes)
        || array_column($body['requests'],'method') !== ['POST','POST','POST']) {
        http_response_code(400);
        exit;
    }
}
function ow_elapsed_cpu(): int {
    $r=getrusage();
    return 1000000*($r['ru_utime.tv_sec']+$r['ru_stime.tv_sec'])+
        $r['ru_utime.tv_usec']+$r['ru_stime.tv_usec'];
}
$before=ow_elapsed_cpu();
define('ABSPATH', "$dir/wordpress/");
define('DB_NAME', 'offerwatch');
define('DB_USER', 'observer');
define('DB_PASSWORD', getenv('OW_DB_PASS'));
define('DB_HOST', "localhost:$dir/store.sock");
define('DB_CHARSET', 'utf8mb4');
define('DB_COLLATE', '');
$table_prefix = 'ow_';
foreach (['AUTH','SECURE_AUTH','LOGGED_IN','NONCE'] as $type) {
    foreach (['KEY','SALT'] as $what) define($type.'_'.$what,hash('sha512',getenv('OW_SALT').$type.$what));
}
define('WP_HOME','http://offerwatch.invalid');
define('WP_SITEURL', WP_HOME);
define('WP_ENVIRONMENT_TYPE','local');
define('WP_HTTP_BLOCK_EXTERNAL',true);
define('DISALLOW_FILE_MODS',true);
define('DISABLE_WP_CRON',true);
define('AUTOMATIC_UPDATER_DISABLED',true);
define('WP_DEBUG',false);
define('WP_TEMP_DIR',$dir);
define('WP_USE_THEMES',false);
foreach (['pre_wp_mail'=>static fn()=>true,
          'pre_http_request'=>static fn()=>new WP_Error('offline','No remote calls in lab')] as $hook=>$fn) {
    $GLOBALS['wp_filter'][$hook][PHP_INT_MAX][]=['function'=>$fn,'accepted_args'=>0];
}
require ABSPATH.'wp-settings.php';
if (get_current_user_id() !== 0 || !defined('WC_ABSPATH') || !did_action('wp_loaded')) {
    throw new RuntimeException('Expected synthetic guest');
}
$calls = 0;
$start = $wpdb->num_queries;
add_filter('rest_request_after_callbacks', static function ($res) use (&$calls) {
    ++$calls;
    return $res;
},500);
register_shutdown_function(static function () use ($dir,$before,$start,&$calls) {
    global $wpdb;
    $row=[$calls,$start,$wpdb->num_queries,ow_elapsed_cpu()-$before];
    file_put_contents("$dir/metrics",json_encode($row)."\n",FILE_APPEND);
});
$GLOBALS['wp']->query_vars['rest_route']='/wc/store/v1/'.$path;
rest_api_loaded();

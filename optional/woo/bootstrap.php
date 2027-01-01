<?php
// This CLI bootstrap is separate from the CMS tree and accepts no installation path.
if (PHP_SAPI !== 'cli' || defined('ABSPATH')) exit(1);
$dir = getenv('OW_LAB');
if (!$dir || $dir !== getcwd() || !preg_match('~/tmp/ow-wc-[a-zA-Z0-9_\-]+$~D', $dir) ||
    !is_file("$dir/wordpress/wp-settings.php") || is_file("$dir/wordpress/wp-config.php") ||
    !getenv('OW_DB_PASS') || !getenv('OW_SALT')) exit(1);
$role = $argv[1] ?? '';
$input = json_decode(stream_get_contents(STDIN), true, 32, JSON_THROW_ON_ERROR);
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
define('WP_ENVIRONMENT_TYPE',
    in_array($role, ['prices','cart_window'], true) && ($input['production'] ?? false) === true ? 'production' : 'local');
if ($role === 'cart_window') {
    define('OFFERWATCH_WINDOW', $input['allowed'] ?? []);
}
define('WP_HTTP_BLOCK_EXTERNAL',true);
define('DISALLOW_FILE_MODS',true);
define('DISABLE_WP_CRON',true);
define('AUTOMATIC_UPDATER_DISABLED',true);
define('WP_INSTALLING',$role==='install');
define('WP_DEBUG',false);
define('WP_TEMP_DIR',$dir);
define('WP_USE_THEMES', false);
$_SERVER['HTTP_HOST']='offerwatch.invalid';
$_SERVER['SERVER_NAME']=$_SERVER['HTTP_HOST'];
$_SERVER['SERVER_PORT']='80';
$_SERVER['REQUEST_METHOD']='GET';
$_SERVER['SCRIPT_NAME']='/index.php';
$_SERVER['PHP_SELF']='/index.php';
$_SERVER['REQUEST_URI']='/';
if ($role==='workload') $_SERVER['REQUEST_URI']='/wp-json/wc/store/v1/'.(($input['op'] ?? '') === 'resume' ? 'cart' : 'products');
$_SERVER['REMOTE_ADDR']='127.0.0.1';
if (($role === 'preflight' && ($input['op'] ?? '') === 'render') ||
    ($role === 'prices' && ($input['op'] ?? '') === 'admin')) {
    define('WP_ADMIN', true);
    $_SERVER['SCRIPT_NAME'] = $_SERVER['PHP_SELF'] = '/wp-admin/admin.php';
    $_GET['page'] = $role === 'prices' ? 'offerwatch-prices' : 'offerwatch';
    $_SERVER['REQUEST_URI'] = '/wp-admin/admin.php?page=' . $_GET['page'];
}
foreach (['pre_wp_mail'=>static fn()=>true,
          'pre_http_request'=>static fn()=>new WP_Error('offline','No remote calls in lab')] as $hook=>$fn) {
    $GLOBALS['wp_filter'][$hook][PHP_INT_MAX][]=['function'=>$fn,'accepted_args'=>0];
}
ob_start();
require ABSPATH.'wp-settings.php';
function ow_reply(array $data): never {
    if (trim(ob_get_clean())!=='') throw new RuntimeException('Unrecognized store output');
    echo json_encode($data,JSON_UNESCAPED_SLASHES|JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR),"\n";
    exit(0);
}
if ($role==='install') {
    require_once ABSPATH.'wp-admin/includes/upgrade.php';
    $result=wp_install('Offline lab','local-operator','owner@example.invalid',false,'',bin2hex(random_bytes(32)));
    if (is_wp_error($result) || empty($result['user_id'])) throw new RuntimeException('Local installation failed');
    $zone = $input['zone'] ?? 'Asia/Seoul';
    if (!in_array($zone, ['Asia/Seoul','UTC','Asia/Kolkata','Europe/Paris','America/New_York'],true)) {
        throw new RuntimeException('Unsupported test zone');
    }
    update_option('timezone_string',$zone);
    update_option('woocommerce_allow_tracking','no');
    ow_reply(['installed'=>true]);
}
if ($role==='activate') {
    require_once ABSPATH.'wp-admin/includes/plugin.php';
    $result=activate_plugin('woocommerce/woocommerce.php');
    if (is_wp_error($result)) throw new RuntimeException('Activation failed '.$result->get_error_code());
    ow_reply(['activated'=>true]);
}
wp_set_current_user(0);
if (!did_action('woocommerce_init') || !defined('WC_VERSION') || WC_VERSION!=='11.4.1' || $wp_version!=='7.2') {
    throw new RuntimeException('Missing expected local plugin versions');
}
if ($role==='versions') ow_reply(['wordpress'=>$wp_version,'woocommerce'=>WC_VERSION,'php'=>PHP_VERSION,
  'database'=>$wpdb->db_version(),'timezone'=>wp_timezone_string(),'db_schema'=>get_option('woocommerce_db_version')]);
if ($role==='sale_card') {
    require __DIR__.'/sale_card.php';
    ow_reply(ow_sale_card($input));
}
if ($role==='store_return') {
    require __DIR__.'/store_return.php';
    ow_reply(ow_store_return($input));
}
if ($role==='cart_window') {
    require __DIR__.'/cart_window.php';
    ow_reply(ow_cart_window($input));
}
if ($role==='dates') {
    require __DIR__.'/dates.php';
    ow_reply(offerwatch_dates($input['extra'] ?? []));
}
if ($role==='merchant_rehearsal') {
    // Read the generator's original CSV bytes. Only synthetic new drafts can be imported.
    require_once __DIR__.'/patch.php';
    offerwatch_patch_guard();
    require_once ABSPATH.'wp-admin/includes/class-wp-importer.php';
    require_once WC_ABSPATH.'includes/import/class-wc-product-csv-importer.php';
    $mapping = [
        'SKU' => 'sku', 'Name' => 'name', 'Published' => 'published',
        'Regular price' => 'regular_price', 'Sale price' => 'sale_price',
        'Date sale price starts' => 'date_on_sale_from', 'Date sale price ends' => 'date_on_sale_to',
    ];
    $csv = $input['csv'] ?? null;
    if (!is_string($csv) || strlen($csv) > 16384 || !str_ends_with($csv, "\n")) {
        throw new RuntimeException('Expected a synthetic draft batch');
    }
    $lines = explode("\n", substr($csv, 0, -1));
    if (array_shift($lines) !== implode(',', array_keys($mapping)) || count($lines) !== 98) {
        throw new RuntimeException('Unexpected draft columns or count');
    }
    $stamp = '2032-0[56]-\d\dT\d\d:\d\d:\d\dZ';
    $seen = [];
    foreach ($lines as $line) {
        if (!preg_match("/^(OW-[A-F0-9]{12}-[A-F0-9]{8}),\\1,-1,900000,700000,$stamp,$stamp$/D", $line, $m)
            || isset($seen[$m[1]])) {
            throw new RuntimeException('Unexpected synthetic draft row');
        }
        $seen[$m[1]] = true;
    }
    $file = $dir . '/drafts-' . bin2hex(random_bytes(12)) . '.csv';
    try {
        if (file_put_contents($file, $csv) !== strlen($csv)) {
            throw new RuntimeException('Incomplete local CSV');
        }
        $loader = new WC_Product_CSV_Importer($file, [
            'mapping' => $mapping, 'update_existing' => false, 'parse' => true, 'prevent_timeouts' => false,
        ]);
        $result = $loader->import();
    } finally {
        if (is_file($file)) unlink($file);
    }
    if (count($result['imported']) !== 98 || $result['failed'] || $result['skipped']
        || $result['updated'] || !empty($result['warnings'])) {
        throw new RuntimeException('Incomplete synthetic import');
    }
    ow_reply(['imported' => count($result['imported'])]);
}
if ($role==='patch') {
    require __DIR__.'/patch.php';
    ow_reply(offerwatch_patch($input));
}
if ($role==='preflight') {
    require __DIR__.'/preflight.php';
    ow_reply(ow_preflight($input));
}
if ($role==='prices') {
    require __DIR__.'/prices.php';
    ow_reply(ow_prices($input));
}
if ($role==='terms_signal') {
    require __DIR__.'/terms_signal.php';
    ow_reply(ow_terms_signal());
}
if ($role==='native_feed') {
    require __DIR__.'/native_feed.php';
    ow_reply(ow_native_feed($input));
}
if ($role==='start_fields') {
    require __DIR__.'/start_fields.php';
    ow_reply(ow_start_fields($input));
}
if ($role==='change_end') {
    require __DIR__.'/change_end.php';
    ow_reply(ow_change_end($input));
}
if ($role==='workload') {
    require __DIR__.'/workload.php';
    ow_reply(ow_workload($input));
}
if ($role==='zones') {
    require __DIR__.'/zones.php';
    ow_reply(ow_zones($input));
}
if ($role==='note') {
    require __DIR__.'/note.php';
    ow_reply(ow_note($input));
}
if ($role==='window') {
    require __DIR__.'/window.php';
    ow_reply(offerwatch_window($input));
}
if ($role==='hooks') {
    require __DIR__.'/hooks.php';
    ow_reply(offerwatch_hooks($input));
}
if ($role==='batch') {
    require __DIR__.'/batch.php';
    ow_reply(offerwatch_batch($input));
}
if ($role==='discovery') {
    require __DIR__.'/fixture.php';
    require __DIR__.'/discovery.php';
    ow_reply(ow_discovery($input));
}
if ($role==='watch') {
    require __DIR__.'/watch.php';
    ow_reply(ow_watch($input));
}
if ($role==='cart') {
    require __DIR__.'/cart.php';
    ow_reply(offerwatch_cart((int)$input['id'],$input));
}
if ($role==='doorway') {
    require __DIR__.'/../doorway.php';
    exit(1);
}
if ($role==='signpost') {
    require __DIR__.'/../signpost.php';
    exit(1);
}
if ($role==='rest') {
    require __DIR__.'/rest.php';
    ow_reply(offerwatch_rest((int)$input['id'],$input));
}
require __DIR__.'/fixture.php';
ow_reply(ow_fixture($role,$input));

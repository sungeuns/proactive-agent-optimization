<?php
// Temporary terminal for a single-item trial. Never accepts customer credentials.
if (PHP_SAPI!=='cli-server'||!defined('ABSPATH')||!WP_HTTP_BLOCK_EXTERNAL||!DISABLE_WP_CRON||
    wp_get_environment_type()!=='local'||ABSPATH!==getenv('OW_LAB').'/wordpress/'||
    !getenv('OW_LAB_KEY')||!hash_equals(getenv('OW_LAB_KEY'),$_SERVER['HTTP_X_OW_LAB']??'')||
    ($_SERVER['REMOTE_ADDR']??'')!=='127.0.0.1'||get_current_user_id()!==0||WC_VERSION!=='11.4.1'||
    !preg_match('~^/tmp/ow-wc-[a-z0-9_]+$~D',getenv('OW_LAB'))) exit(1);

function shelf_need($ok) {
    if (!$ok) throw new RuntimeException('Unexpected lab conditions');
}
function shelf_now(): int {return (int)floor(microtime(true)*1000);}
if ($extra=get_option('shelf_extra')) {
    add_action('woocommerce_cart_calculate_fees',static function($cart) use($extra) {
        foreach($cart->get_cart() as $line) {
            if ($line['data']->get_sku()===$extra) $cart->add_fee('Synthetic packing',1,false);
        }
    });
}
if ($path!=='lab-quote') return;
header_register_callback(static function(){
    foreach (['Set-Cookie','Cart-Token','Nonce','Nonce-Timestamp','X-WP-Nonce'] as $n) header_remove($n);
    header('Cache-Control: private, no-store');
});
try {
    shelf_need(($_SERVER['REQUEST_METHOD']??'')==='POST'&&($_SERVER['CONTENT_TYPE']??'')==='application/json'&&
        (int)($_SERVER['CONTENT_LENGTH']??0)<=128);
    foreach(['HTTP_COOKIE','HTTP_AUTHORIZATION','HTTP_CART_TOKEN','HTTP_NONCE'] as $n) shelf_need(!isset($_SERVER[$n]));
    $input=json_decode(file_get_contents('php://input'),true,4,JSON_THROW_ON_ERROR);
    shelf_need(array_keys($input)===['sku','zone']&&preg_match('/^OW-[A-H]$/D',$input['sku'])
        &&in_array($input['zone'],['04524','63122'],true));
    require __DIR__.'/one.php';
    $result=shelf_cart($input);
    unset($result['started'],$result['finished']);
    header('Content-Type: application/json');
    echo wp_json_encode($input+['quantity'=>1,'currency'=>'KRW']+$result);
} catch(Throwable $e) {
    http_response_code(500);
    echo '{"status":"unconfirmed"}';
}
exit;

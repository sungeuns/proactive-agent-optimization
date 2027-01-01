<?php
// Only the first synthetic coupon in the existing isolated CLI shop can move.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || getcwd() !== getenv('OW_LAB') || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL
    || WP_HOME !== 'http://offerwatch.invalid' || DB_HOST !== 'localhost:'.getcwd().'/store.sock'
    || ($GLOBALS['role']??null)!=='versions' || !isset($GLOBALS['input']['expiry_shift'])) return;
add_action('wp_loaded',static function(){
    $delta=$GLOBALS['input']['expiry_shift'];
    $cfg=OFFERWATCH_ISLANDS;
    if (!in_array($delta,[0,60],true) || count($cfg['coupons'])!==150 || get_current_user_id()!==0)
        throw new RuntimeException('Wrong shift');
    $id=array_key_first($cfg['coupons']);
    [$code,$amount,$planned]=$cfg['coupons'][$id];
    $c=new WC_Coupon($id);
    $start=(int)floor(microtime(true)*1000);
    if ($c->get_code()!==strtolower($code) || $c->get_date_expires()->getTimestamp()!==$planned+60-$delta)
        throw new RuntimeException('Unexpected expiry');
    $c->set_date_expires($planned+$delta);
    $saved=new WC_Coupon($c->save());
    $end=$saved->get_date_expires()->getTimestamp();
    if ($end!==$planned+$delta) throw new RuntimeException('Expiry drift');
    $finish=(int)floor(microtime(true)*1000);
    $body=json_encode(compact('start','finish','end','delta'),JSON_THROW_ON_ERROR);
    if (file_put_contents(getcwd().'/islands-expiry.json',$body)!==strlen($body)) throw new RuntimeException('No trace');
},36);

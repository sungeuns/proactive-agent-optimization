<?php
// Private CLI fixture. Generate the code only after the host has registered a watch.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || getcwd() !== getenv('OW_LAB') || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL
    || WP_HOME !== 'http://offerwatch.invalid' || DB_HOST !== 'localhost:'.getcwd().'/store.sock'
    || ($GLOBALS['role']??null)!=='versions' || !isset($GLOBALS['input']['bulletin'])) return;

add_action('wp_loaded', static function () {
    if (get_current_user_id() !== 0) throw new RuntimeException('Guest fixture only');
    $request=$GLOBALS['input']['bulletin'];
    $item=wc_get_product($request['id']);
    if (!$item || $item->get_price()!=104200 || !in_array($item->get_sku(),['UTC','BEAM-17'],true)
        || !in_array($request['life'],[3,12],true)) throw new RuntimeException('Expected seeded store');
    if ($item->get_sku()==='UTC') {
        $item->set_sku('BEAM-17');
        $item->save();
    }
    $generate=static function () {
        $text='';
        for ($n=0;$n<4;$n++) $text.=chr(random_int(65,90));
        return $text.sprintf('%04d',random_int(0,9999));
    };
    $code=$generate();
    $other=str_contains($request['template'],'{other}')?$generate():null;
    if (wc_get_coupon_id_by_code($code) || ($other && wc_get_coupon_id_by_code($other)))
        throw new RuntimeException('Coupon collision');
    $coupon=new WC_Coupon();
    $coupon->set_code(strtolower($code));
    $coupon->set_discount_type('fixed_cart');
    $coupon->set_amount(10000);
    $coupon->set_product_ids([$item->get_id()]);
    $coupon->set_individual_use(true);
    $coupon->set_minimum_amount($request['deny']?104201:0);
    $end=time()+$request['life'];
    $coupon->set_date_expires($end);
    $saved=new WC_Coupon($coupon->save());
    if (!$saved->get_id() || $saved->get_date_expires()->getTimestamp()!==$end
        || $saved->get_code()!==strtolower($code) || $saved->get_amount()!=10000
        || $saved->get_product_ids()!==[$item->get_id()]) throw new RuntimeException('Invalid coupon');
    $body=OfferWatch\Bulletin\render($request['template'],$item->get_sku(),strtoupper($saved->get_code()),
        $saved->get_date_expires()->getTimestamp(),$other,true);
    $issued=(int)floor(microtime(true)*1000);
    $output=json_encode(compact('body','issued','code','other','end'),JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);
    if (file_put_contents(getcwd().'/published.json',$output)!==strlen($output))
        throw new RuntimeException('No private fixture output');
});

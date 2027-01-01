<?php
// Local fixture only. Never install this controller in a real shop.
if (PHP_SAPI!=='cli' || !defined('WP_CLI') || !WP_CLI || get_current_user_id()
    || WP_HOME!=='http://offerwatch.invalid' || !WP_HTTP_BLOCK_EXTERNAL
    || DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock'
    || !DISABLE_WP_CRON || wp_get_environment_type()!=='local'
    || time()>=OFFERWATCH_CHANGES['until']) exit(2);

function ow_fare_run(string $op) {
    $lab=getenv('OW_LAB');
    if ($op==='build' || $op==='tune') {
        require $lab.'/build.php';
        if ($op==='build') return ow_notice_seed();
        ow_notice_manager();
        $limit=(int)file_get_contents($lab.'/fare.limit');
        ow_l_check(in_array($limit,[0,96000,95000,94100,93000,85100],true));
        $ids=get_option('ow_methods');
        update_option('woocommerce_free_shipping_'.$ids['free_shipping'].'_settings',[
            'title'=>'Minimum order','requires'=>'min_amount','min_amount'=>(string)($limit?:96000),
            'ignore_discounts'=>'no',
        ]);
        update_option('woocommerce_flat_rate_'.$ids['flat_rate'].'_settings',[
            'title'=>'Standard','cost'=>'4000','tax_status'=>'none','type'=>'order',
        ]);
        update_option('woocommerce_shipping_hide_rates_when_free',$limit?'yes':'no');
        WC_Cache_Helper::get_transient_version('shipping',true);
        return $limit;
    }
    if ($op!=='farelist' && $op!=='farecookie') return ow_fresh_list($op);
    $approved=json_decode(file_get_contents($lab.'/fare-approved.json'),true,8,JSON_THROW_ON_ERROR);
    require $lab.'/notice-helper.php';
    require $lab.'/fare-helper.php';
    ow_l_check(OfferWatch_Notice::register($approved) && OfferWatch_Fare::register($approved));
    if ($op==='farecookie') $_COOKIE['ow_probe']='local';
    $raw=ow_gap_list('catalog');
    $file=fopen($lab.'/fare-body.json','xb');
    ow_l_check(!get_current_user_id() && $file && fwrite($file,$raw)===strlen($raw) && fclose($file));
    return strlen($raw);
}

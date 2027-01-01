<?php
// For the isolated local lab only. Only the separate, read-only helper is portable.
if (PHP_SAPI!=='cli' || !defined('WP_CLI') || !WP_CLI || get_current_user_id()
    || WP_HOME!=='http://offerwatch.invalid' || !WP_HTTP_BLOCK_EXTERNAL
    || DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock'
    || !DISABLE_WP_CRON || wp_get_environment_type()!=='local'
    || time()>=OFFERWATCH_CHANGES['until']) exit(2);
function ow_renew_run(string $op) {
    $lab=getenv('OW_LAB');
    if ($op==='echo' || $op==='mask') {
        $ids=json_decode(file_get_contents($lab.'/fare-approved.json'),true,8,JSON_THROW_ON_ERROR);
        $data=json_decode(file_get_contents($lab.'/regular.json'),true,8,JSON_THROW_ON_ERROR);
        require $lab.'/renew-helper.php';
        if ($op==='mask') {
            $bad=$data;
            $bad['WX-101']['private']='bad';
            $copy=$data;
            $copy['WX-101']['id']++;
            return [OfferWatch_Renew::register([],[]),OfferWatch_Renew::register($ids,$bad),
                OfferWatch_Renew::register($ids,$copy)];
        }
        ow_l_check(OfferWatch_Renew::register($ids,$data));
        return ow_echo_run($op);
    }
    if (!in_array($op,['prepare','restore','discount','fragments'],true)) return ow_echo_run($op);
    require $lab.'/build.php';
    if ($op==='fragments') {
        $pages=[];
        foreach(range(101,108) as $n) $pages["WX-$n"]=ow_notice_item($n);
        $file=fopen($lab.'/pages.json','xb');
        $raw=wp_json_encode($pages,JSON_THROW_ON_ERROR);
        ow_l_check($file && fwrite($file,$raw)===strlen($raw) && fclose($file));
        return strlen($raw);
    }
    ow_notice_manager();
    $t=json_decode(file_get_contents($lab.'/sale-time.json'),true,8,JSON_THROW_ON_ERROR);
    ow_l_check(is_int($t) && time()<$t && $t<time()+28);
    $result=[];
    foreach(range(101,108) as $n) {
        $sku="WX-$n";
        $sale=(string)(95000-100*($n-101));
        if ($op==='prepare') {
            ow_l_check(!wc_get_product_id_by_sku($sku) && time()<$t-18);
            $p=new WC_Product_Simple();
            $p->set_name("Notice $n");
            $p->set_sku($sku);
            $p->set_status('publish');
            $p->set_tax_status('none');
            $p->set_regular_price('120000');
            $p->set_price('120000');
            if ($n>=105) {
                $p->set_date_on_sale_from($t-18);
                $p->set_date_on_sale_to($t+10);
                $p->set_sale_price($sale);
            }
        } else {
            $p=wc_get_product(ow_w_id($n));
            if ($op==='restore') {
                if ($n<107) continue;
                $p->set_date_on_sale_from(null);
                $p->set_date_on_sale_to(null);
                $p->set_sale_price('');
                $p->set_price('120000');
            } else {
                ow_l_check($t-3<=time());
                $p->set_date_on_sale_from($t-(in_array($n,[101,102,105,106],true)?3:18));
                $p->set_date_on_sale_to($t+10);
                $p->set_sale_price($sale);
                $p->set_price($sale);
            }
        }
        $result[$sku]=$p->save();
        ow_l_check($result[$sku]===ow_w_id($n));
    }
    return $result;
}

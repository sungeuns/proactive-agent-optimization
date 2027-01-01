<?php
// Only available inside the disposable WP-CLI fixture.
if (PHP_SAPI!=='cli' || !defined('WP_CLI') || !WP_CLI || get_current_user_id()
    || WP_HOME!=='http://offerwatch.invalid' || !WP_HTTP_BLOCK_EXTERNAL
    || DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock'
    || !DISABLE_WP_CRON || wp_get_environment_type()!=='local'
    || time()>=OFFERWATCH_CHANGES['until']) exit(2);

function ow_returns_run(string $op) {
    if (!in_array($op,['prepare','early','late','discount','fragments'],true)) return ow_echo_run($op);
    $lab=getenv('OW_LAB');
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
    [$t,$variant]=json_decode(file_get_contents($lab.'/returns.json'),true,8,JSON_THROW_ON_ERROR);
    ow_l_check(is_int($t) && time()<$t && $t<time()+28 && in_array($variant,['A','B','fare'],true));
    $first=$variant==='B'?[102,107]:[101,108];
    $second=$variant==='B'?[103,106]:[104,105];
    $ids=[];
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
            $p->set_date_on_sale_from($t-18);
            $p->set_date_on_sale_to($t+10);
            $p->set_sale_price($sale);
        } else {
            $p=wc_get_product(ow_w_id($n));
            if (($op==='early' && in_array($n,$first,true)) || ($op==='late' && in_array($n,$second,true))) {
                $p->set_date_on_sale_from(null);
                $p->set_date_on_sale_to(null);
                $p->set_sale_price('');
                $p->set_price('120000');
            } elseif ($op==='discount' || ($op==='late' && in_array($n,$first,true))) {
                $fresh=$op==='discount' && in_array($n,[101,102,105,106],true);
                ow_l_check(!$fresh || $t-3<=time());
                $p->set_date_on_sale_from($t-($fresh?3:18));
                $p->set_date_on_sale_to($t+10);
                $p->set_sale_price($sale);
                $p->set_price($sale);
            } else continue;
        }
        $ids[$sku]=$p->save();
        ow_l_check($ids[$sku]===ow_w_id($n));
    }
    return $ids;
}

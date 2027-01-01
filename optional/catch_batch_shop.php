<?php
// Only loaded inside the isolated guest worker after the ledger and window guards.
if (PHP_SAPI!=='cli' || !defined('WP_CLI') || !WP_CLI || get_current_user_id()
    || WP_HOME!=='http://offerwatch.invalid' || !WP_HTTP_BLOCK_EXTERNAL
    || DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock'
    || time()>=OFFERWATCH_CHANGES['until']) exit(2);

function ow_batch_shop_run(string $op) {
    if ($op==='catalog') {
        $body=ow_gap_list('catalog');
        $file=fopen(getenv('OW_LAB').'/list.json','xb');
        ow_l_check($file && fwrite($file,$body)===strlen($body) && fclose($file));
        return strlen($body);
    }
    if (preg_match('/^bill ([0-9]{3})$/D',$op,$m)) {
        $n=(int)$m[1];
        ow_l_check($n>=101 && $n<=200);
        $cart=ow_w_cart($n);
        $cart['stock']=wc_get_product(ow_w_id($n))->is_in_stock();
        return $cart;
    }
    ow_l_check($op==='batch');
    $manager=get_user_by('login','lead-manager');
    ow_l_check($manager && user_can($manager,'manage_woocommerce'));
    wp_set_current_user($manager->ID);
    $ids=[];
    foreach (range(101,200) as $n) {
        $sku="WX-$n";
        ow_l_check(!wc_get_product_id_by_sku($sku));
        $p=new WC_Product_Simple();
        $p->set_name("Batch $n");
        $p->set_sku($sku);
        $p->set_status('publish');
        $p->set_tax_status('none');
        $p->set_regular_price('120000');
        $p->set_sale_price('95000');
        $p->set_price('95000');
        $ids[$sku]=$p->save();
        ow_l_check($ids[$sku]===ow_w_id($n));
    }
    return $ids;
}

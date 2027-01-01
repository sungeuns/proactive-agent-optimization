<?php
// Local, anonymous product rendering inside the disposable guarded Woo fixture.
if (PHP_SAPI!=='cli' || !defined('WP_CLI') || !WP_CLI || get_current_user_id()
    || WP_HOME!=='http://offerwatch.invalid' || !WP_HTTP_BLOCK_EXTERNAL
    || DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock'
    || !DISABLE_WP_CRON || wp_get_environment_type()!=='local'
    || time()>=OFFERWATCH_CHANGES['until']) exit(2);

function ow_batch_view(): array {
    global $product;
    $views=[];
    foreach (range(1,6) as $n) {
        $product=wc_get_product(ow_w_id($n));
        $schema=new WC_Structured_Data();
        $schema->generate_product_data($product);
        ob_start();
        woocommerce_template_single_price();
        $html=ob_get_clean();
        $ld=$schema->get_structured_data(['product']);
        $script='<script type="application/ld+json">'.wc_esc_json(wp_json_encode($ld,JSON_HEX_TAG|JSON_HEX_AMP|JSON_UNESCAPED_SLASHES),true).'</script>';
        $views[]=['html'=>$html, 'script'=>$script, 'sku'=>$product->get_sku(),
            'unit'=>(int)$product->get_price('edit'), 'sale'=>$product->is_on_sale(),
            'start'=>$product->get_date_on_sale_from('edit')?->getTimestamp(),
            'end'=>$product->get_date_on_sale_to('edit')?->getTimestamp(),
            'stock'=>$product->is_in_stock()];
    }
    return $views;
}
function ow_batch_run(string $op) {
    if ($op==='batchview') return ow_batch_view();
    if ($op!=='switchsale') return ow_gap_run($op);
    $manager=get_user_by('login','lead-manager');
    ow_l_check($manager && user_can($manager,'manage_woocommerce'));
    wp_set_current_user($manager->ID);
    $short=wc_get_product(ow_w_id(4))->get_date_on_sale_to()->getTimestamp()-8;
    ow_l_check(time()<$short && $short<=time()+3);
    foreach ([3,4,5] as $n) {
        $p=wc_get_product(ow_w_id($n));
        if ($n===3) {
            $p->set_date_on_sale_from(null);
            $p->set_date_on_sale_to(null);
            $p->set_sale_price('');
            $p->set_price($p->get_regular_price());
        } elseif ($n===4) {
            $p->set_date_on_sale_to($short);
        } else {
            $p->set_sale_price('89000');
            $p->set_price('89000');
        }
        $p->save();
    }
    return ow_l_now();
}

<?php
// Each representation runs in a dedicated anonymous process in the isolated shop.
shelf_need(PHP_SAPI==='cli' && WP_HTTP_BLOCK_EXTERNAL && !get_current_user_id() &&
    WP_HOME==='http://offerwatch.invalid' && !wp_using_ext_object_cache());

function shb_public(string $mode, array $ids): string|array {
    shelf_need(wp_cache_flush() && !get_current_user_id());
    if ($mode==='seller') {
        return shelfbell_read(wc_get_product($ids['OW-Q']));
    }
    if ($mode==='html') {
        global $product, $post;
        $post=get_post($ids['OW-BED']);
        $product=wc_get_product($ids['OW-BED']);
        shelf_need($post && $product instanceof WC_Product_Variable);
        ob_start();
        try {
            woocommerce_variable_add_to_cart();
            $raw=ob_get_contents();
        } finally {
            ob_end_clean();
        }
    } else {
        shelf_need($mode==='api');
        $request=new WP_REST_Request('GET','/wc/store/v1/products/'.$ids['OW-Q']);
        $response=rest_do_request($request);
        shelf_need($response->get_status()===200);
        $raw=wp_json_encode(rest_get_server()->response_to_data($response,false));
    }
    shelf_need(is_string($raw) && strlen($raw)>0 && strlen($raw)<=65536);
    return $raw;
}

if ($input['op']==='cb_worker' && in_array($input['mode'],['html','api','seller'],true)) {
    $mode=$input['mode'];
    if ($mode==='seller') require_once '/lab/tools/offerwatch_renew_shelfbell_woo.php';
    $ids=get_option('shelf_ids');
    shelf_need(isset($ids['OW-Q'],$ids['OW-BED']));
    cb_send(['ready'=>$mode]);
    while (($command=fgets(STDIN,32))!==false) {
        if ($command==="close\n") {
            cb_send(['closed'=>$mode]);
            exit(0);
        }
        shelf_need($command==="read\n");
        cb_send(qb_measure(static fn()=>shb_public($mode,$ids)));
    }
    exit(1);
}

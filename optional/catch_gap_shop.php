<?php
// Called only by the restricted Woo CLI lab after the ledger and window guards.
if (PHP_SAPI!=='cli' || !defined('WP_CLI') || !WP_CLI || get_current_user_id()
    || WP_HOME!=='http://offerwatch.invalid' || !WP_HTTP_BLOCK_EXTERNAL
    || DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock'
    || time()>=OFFERWATCH_CHANGES['until']) exit(2);

function ow_gap_list(string $op): string {
    $file=$op==='catalog'?'current.query':'test.query';
    parse_str(file_get_contents(getenv('OW_LAB').'/'.$file),$params);
    $r=new WP_REST_Request('GET','/wc/store/v1/products');
    $r->set_query_params($params);
    $response=rest_do_request($r);
    ow_l_check($response->get_status()===200 && !get_current_user_id());
    // rest_do_request dispatches internally; apply the normal WP REST field projection.
    $response=rest_filter_response_fields($response,rest_get_server(),$r);
    return wp_json_encode($response->get_data(),JSON_THROW_ON_ERROR);
}

function ow_gap_run(string $op) {
    if ($op==='catalog' || $op==='outsiders') return ow_gap_list($op);
    if ($op!=='announce' && $op!=='withdraw') return ow_w_run($op);
    $manager=get_user_by('login','lead-manager');
    ow_l_check($manager && user_can($manager,'manage_woocommerce'));
    wp_set_current_user($manager->ID);
    if ($op==='announce') return json_decode(OfferWatch_Check_Windows::export(ow_w_select([1,2])),true,8,JSON_THROW_ON_ERROR);
    $p=wc_get_product(ow_w_id(2));
    $p->set_sale_price('');
    $p->set_date_on_sale_from(null);
    $p->set_date_on_sale_to(null);
    $p->save();
    return ow_l_now();
}

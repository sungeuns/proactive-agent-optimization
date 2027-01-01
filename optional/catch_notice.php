<?php
// Only loaded after the full isolated checkout and display lab guards.
if (PHP_SAPI!=='cli' || !defined('WP_CLI') || !WP_CLI || get_current_user_id()
    || WP_HOME!=='http://offerwatch.invalid' || !WP_HTTP_BLOCK_EXTERNAL
    || DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock'
    || !DISABLE_WP_CRON || wp_get_environment_type()!=='local'
    || time()>=OFFERWATCH_CHANGES['until']) exit(2);

function ow_fresh_list(string $op) {
    if ($op!=='notice' && $op!=='pins') return ow_batch_run($op);
    $approved=[];
    foreach(range(1,6) as $n) $approved[ow_w_id($n)]="WX-$n";
    if ($op==='pins') return array_flip($approved);
    require getenv('OW_LAB').'/notice-helper.php';
    ow_l_check(OfferWatch_Notice::register($approved));
    parse_str(file_get_contents(getenv('OW_LAB').'/notice.query'), $params);
    $r=new WP_REST_Request('GET','/wc/store/v1/products');
    $r->set_query_params($params);
    $response=rest_do_request($r);
    ow_l_check($response->get_status()===200 && !get_current_user_id());
    $response=rest_filter_response_fields($response,rest_get_server(),$r);
    return wp_json_encode($response->get_data(),JSON_THROW_ON_ERROR);
}

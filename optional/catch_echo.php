<?php
// Disposable CLI fixture only. Never register this controller on the store.
if (PHP_SAPI!=='cli' || !defined('WP_CLI') || !WP_CLI || get_current_user_id()
    || WP_HOME!=='http://offerwatch.invalid' || !WP_HTTP_BLOCK_EXTERNAL
    || DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock'
    || !DISABLE_WP_CRON || wp_get_environment_type()!=='local'
    || time()>=OFFERWATCH_CHANGES['until']) exit(2);

function ow_echo_run(string $op) {
    if ($op!=='echo') return ow_fare_run($op);
    $lab=getenv('OW_LAB');
    $ids=json_decode(file_get_contents($lab.'/fare-approved.json'),true,8,JSON_THROW_ON_ERROR);
    $request=json_decode(file_get_contents($lab.'/echo-in.json'),true,8,JSON_THROW_ON_ERROR);
    $legacy=$request['legacy'];
    $check=$request['check'];
    ow_l_check(is_bool($legacy) && ($check===null || (is_string($check) && strlen($check)<=64)));
    require $lab.'/notice-helper.php';
    require $lab.'/fare-helper.php';
    ow_l_check(OfferWatch_Notice::register($ids) && OfferWatch_Fare::register($ids));
    if (!$legacy) {
        require $lab.'/echo-helper.php';
        ow_l_check(OfferWatch_Echo::register($ids));
    }
    parse_str(file_get_contents($lab.'/current.query'),$params);
    $r=new WP_REST_Request('GET','/wc/store/v1/products');
    $r->set_query_params($params);
    if ($check!==null) $r->set_header('x-offerwatch-check',$check);
    if ($request['private']) $r->set_header('cart-token','lab');
    $response=rest_do_request($r);
    ow_l_check($response->get_status()===200 && !get_current_user_id());
    $before=array_change_key_case($response->get_headers());
    $response=apply_filters('rest_post_dispatch',rest_ensure_response($response),rest_get_server(),$r);
    $headers=array_change_key_case($response->get_headers());
    $raw=wp_json_encode($response->get_data(),JSON_THROW_ON_ERROR);
    $file=fopen($lab.'/echo-out.json','xb');
    ow_l_check($file && fwrite($file,$raw)===strlen($raw) && fclose($file));
    return ['bytes'=>strlen($raw),'modified'=>$before['last-modified']??null,
        'outgoing'=>$headers['last-modified']??null,'cache'=>$headers['cache-control']??null];
}

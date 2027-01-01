<?php
// Only in the isolated CLI fixture. Expose the native product collection and edits on three synthetic SKUs.
if (PHP_SAPI !== 'cli' || $role!=='bouquet_store' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type()!=='local' || get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
if (isset($input['query'])) {
    $path=$input['query'];
    if (!is_string($path) || !preg_match('~^include=10,11,12&per_page=3&_fields=id,sku,on_sale,prices,(?:price_html(?:,extensions)?|extensions)$~D',$path)) exit(1);
    parse_str($path,$params);
    $request=new WP_REST_Request('GET','/wc/store/v1/products');
    $request->set_query_params($params);
    $server=rest_get_server();
    $res=rest_do_request($request);
    if ($res->get_status()!==200) exit(1);
    $res=apply_filters('rest_post_dispatch',$res,$server,$request);
    ow_reply($server->response_to_data($res,false));
}
$owner=get_user_by('login','lead-manager');
if (!$owner || !user_can($owner,'manage_woocommerce') || !is_array($input['edit'])) exit(1);
wp_set_current_user($owner->ID);
update_option('woocommerce_coming_soon','no');
update_option('bouquet_fee',$input['fee']?'yes':'no');
$changes=[];
foreach($input['edit'] as $line) {
    [$id,$start,$end,$unit]=$line;
    if(!in_array($id,[10,11,12],true) || isset($changes[$id])) exit(1);
    $p=wc_get_product($id);
    if (!$p || 'LEAD-'.chr(55+$id)!==$p->get_sku() || !$p->is_type('simple')) exit(1);
    if ($unit===null) {
        if ($start!==null || $end!==null) exit(1);
    } elseif (!is_int($unit) || !is_int($start) || !is_int($end) || !in_array($unit,[95300,97500,97501],true)
       || abs(time()-$start)>240 || $start>time() || $end<=time() || $end-time()>240) exit(1);
    $p->set_sale_price($unit===null?'':(string)$unit);
    $p->set_date_on_sale_from($start);
    $p->set_date_on_sale_to($end);
    $p->save();
    $ref=get_post_meta($id,'_offerwatch_next_transition',true);
    if (($unit!==null)!==is_array($ref)) exit(1);
    $changes[$id]=['item'=>$id,'unit'=>$unit,'start'=>$start,'end'=>$end,'transition'=>$ref?:null];
}
ow_reply(array_values($changes));

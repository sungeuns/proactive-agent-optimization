<?php
if (PHP_SAPI !== 'cli' || $role !== 'bell_origin' || !defined('ABSPATH')
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()
    || wp_get_environment_type()!=='local') exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
if ($input['mode']==='price') {
    wp_set_current_user(get_user_by('login','lead-manager')->ID);
    $p=wc_get_product(10);
    if (!$p || $p->get_sku()!=='LOC01') exit(1);
    $p->set_sale_price('97000');
    $p->save();
    ow_reply(['price'=>(int)wc_get_product(10)->get_price()]);
}
$count=$input['count'];
if (!in_array($count,[1,5,26],true)) exit(1);
$items=[];
foreach(range(1,$count) as $n) $items[9+$n]=sprintf('LOC%02d',$n);
define('OFFERWATCH_TAG',['profile'=>'KR-single-no-extras-v1','list'=>true,'until'=>$input['until'],'items'=>$items]);
$cap=$input['mode']==='cap';
$request=new WP_REST_Request('GET',$cap?'/wc/store/v1/products':'/offerwatch/v1/tag-list');
if ($cap) {
    $request->set_query_params(['per_page'=>100,'include'=>array_keys($items),'max_price'=>'100000','_fields'=>'sku']);
} elseif ($input['etag']!==null) {
    $request->set_header('If-None-Match',$input['etag']);
}
$server=rest_get_server();
$before=$wpdb->num_queries;
$start=hrtime(true);
$response=rest_do_request($request);
$response=apply_filters('rest_post_dispatch',$response,$server,$request);
$elapsed=hrtime(true)-$start;
$total=$wpdb->num_queries;
$h=$response->get_headers();
$code=$response->get_status();
$fn=new ReflectionFunction('OfferWatch\\Tag\\snapshot');
$impl=basename($fn->getFileName());
ow_reply(['impl'=>$impl,'query'=>$total-$before,'total'=>$total,'ns'=>$elapsed,'status'=>$code,
    'etag'=>$h['ETag']??null,'body'=>$code===200?wp_json_encode($response->get_data(),JSON_THROW_ON_ERROR):'']);

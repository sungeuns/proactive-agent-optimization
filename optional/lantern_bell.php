<?php
// All mutations are confined to the disposable CLI fixture.
if (PHP_SAPI !== 'cli' || $role !== 'bell' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type() !== 'local') exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
if (!function_exists('OfferWatch\Tag\snapshot')) exit(1);
if ($input['op']==='move') {
    require_once __DIR__.'/woo/fixture.php';
    $target=$input['n'];
    if (!is_int($target)||$target<0||$target>26) exit(1);
    wp_set_current_user(get_user_by('login','lead-manager')->ID);
    if (!current_user_can('manage_woocommerce')) exit(1);
    $prev=(int)get_option('ow_last_n',0);
    $updates=[];
    foreach(array_unique([$prev,$target]) as $n) {
        if ($n<=1) continue;
        $p=wc_get_product($n+9);
        if (!$p || sprintf('LOC%02d',$n)!==$p->get_sku()) exit(1);
        $p->set_sale_price($n===$target?($n===3?'97001':'97000'):'');
        $p->save();
        $updates[]=[(int)$n,(int)wc_get_product($n+9)->get_price()];
    }
    $rule=ow_terms(['cost'=>3000,'threshold'=>$target===1?100000:105000]);
    update_option('ow_last_n',$target);
    ow_reply(compact('prev','target','updates','rule'));
}
if ($input['op']!=='snapshot') exit(1);
$test=$input['test']??'';
$items=[];
foreach(range(1,26) as $n) $items[9+$n]=sprintf('LOC%02d',$n);
if ($test==='wrong') $items[10]='other';
if ($test==='oversize') $items+=array_fill(50,101,'other');
define('OFFERWATCH_TAG',['profile'=>'KR-single-no-extras-v1','list'=>$test!=='off','until'=>$input['until'],'items'=>$items]);
if ($test==='logged') wp_set_current_user(get_user_by('login','local-operator')->ID);
$answer=[];
foreach (['list','sale','cap'] as $mode) {
    $request=new WP_REST_Request('GET',$mode==='list'?'/offerwatch/v1/tag-list':'/wc/store/v1/products');
    if ($mode==='list') {
        if ($test==='extra') $request->set_query_params(['sku'=>'LOC01']);
        if ($test==='cookie') $request->set_header('cookie','session=test');
        if ($test==='auth') $request->set_header('authorization','denied');
        if ($input['etag']) $request->set_header('if-none-match',$input['etag']);
    } else {
        $params=['per_page'=>100,'_fields'=>'sku'];
        if ($mode==='sale') $params['on_sale']='true';
        else $params['max_price']='100000';
        $request->set_query_params($params);
    }
    $start=(int)floor(microtime(true)*1000);
    $server=rest_get_server();
    $before=$wpdb->num_queries;
    $response=rest_do_request($request);
    $response=apply_filters('rest_post_dispatch',$response,$server,$request);
    $h=$response->get_headers();
    $code=$response->get_status();
    $answer[$mode]=['start'=>$start,'finish'=>(int)floor(microtime(true)*1000),'code'=>$code,
        'queries'=>$wpdb->num_queries-$before,'tag'=>$h['ETag']??null,
        'pages'=>$h['X-WP-TotalPages']??null,'policy'=>$h['Cache-Control']??null,
        'raw'=>$code===200?wp_json_encode($response->get_data(),JSON_THROW_ON_ERROR):''];
    if ($test) break;
}
ow_reply($answer);

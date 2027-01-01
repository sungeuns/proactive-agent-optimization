<?php
// Store owner of the disposable shop can change only the synthetic simple SKUs.
if (PHP_SAPI !== 'cli' || !in_array($role,['catchup','lead_woo'],true) || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type() !== 'local' || get_option('active_plugins') !== ['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
if ($role==='lead_woo') {
    if ($input['op']!=='prepare') exit(1);
    $uid=wp_insert_user(['user_login'=>'lead-manager','role'=>'shop_manager','user_pass'=>bin2hex(random_bytes(24))]);
    if (is_wp_error($uid)) exit(1);
    update_option('woocommerce_coming_soon','no');
    ow_reply(['ok'=>true]);
}
$pid=$input['id'];
if (!is_int($pid) || $pid<10 || $pid>35) exit(1);
$manager=get_user_by('login','lead-manager');
if (!$manager || !user_can($manager,'manage_woocommerce')) exit(1);
wp_set_current_user($manager->ID);
$p=wc_get_product($pid);
if (!$p || sprintf('LOC%02d',$pid-9)!==$p->get_sku() || !$p->is_type('simple')) exit(1);
require_once __DIR__.'/woo/hooks.php';
if ($input['op']==='read' || $input['op']==='set') {
    $left=$input['left'];
    $right=$input['right'];
    foreach ([$left,$right] as $n) if (!is_int($n) || $n<60 || $n>120) exit(1);
    function tune($a,$z):array {
        if (!current_user_can('manage_woocommerce')) exit(1);
        $old=get_option('catchup_pair',[0,0]);
        $edits=[];
        foreach ([$a,$z] as $side=>$n) {
            for ($i=min($old[$side],$n)+1;$i<=max($old[$side],$n);$i++) {
                $id=35+120*$side+$i;
                $sku=sprintf('%s%03d',$side?'Z':'A',$i);
                $item=wc_get_product($id);
                if (!$item || $item->get_sku()!==$sku || !$item->is_type('simple')) exit(1);
                $item->set_sale_price($i<=$n?'95000':'');
                $item->save();
                $edits[]=$sku;
            }
        }
        update_option('catchup_pair',[$a,$z]);
        return $edits;
    }
    if ($input['op']==='set') ow_reply(['edits'=>tune($left,$right)]);
    $manager_id=$manager->ID;
    wp_set_current_user(0);
    function read_page($params):array {
        if (get_current_user_id()) exit(1);
        $request=new WP_REST_Request('GET','/wc/store/v1/products');
        $params+=['on_sale'=>'true','per_page'=>100,'orderby'=>'title','order'=>'asc','_fields'=>'id,sku,prices.price,prices.currency_code'];
        $request->set_query_params($params);
        $server=rest_get_server();
        $begin=(int)floor(microtime(true)*1000);
        $response=rest_do_request($request);
        if (200!==$response->get_status() || get_current_user_id()) throw new RuntimeException('Missing page');
        $response=apply_filters('rest_post_dispatch',$response,$server,$request);
        $rows=json_decode(wp_json_encode($response->get_data()),true,64,JSON_THROW_ON_ERROR);
        $headers=array_change_key_case($response->get_headers(),CASE_LOWER);
        if (!isset($headers['x-wp-total'],$headers['x-wp-totalpages'],$headers['last-modified'])) throw new RuntimeException('Missing headers');
        foreach ($rows as $row) {
            if (count($row)!==3 || !is_int($row['id']) || !is_string($row['sku']) || ($row['prices']['currency_code']??'')!=='KRW' || !ctype_digit($row['prices']['price']??'')) exit(1);
        }
        return ['begin'=>$begin,'finish'=>(int)floor(microtime(true)*1000),
            'rows'=>$rows,'total'=>(int)$headers['x-wp-total'],'pages'=>(int)$headers['x-wp-totalpages'],
            'modified'=>$headers['last-modified'],'path'=>'/wp-json/wc/store/v1/products?'.http_build_query($params),
            'body'=>strlen(wp_json_encode($rows,JSON_THROW_ON_ERROR))];
    }
    $n=$input['gap'];
    if (!is_int($n) || $n<1 || $n>8) exit(1);
    $editions=[];
    for ($i=0;$i<$n;++$i) {
        wp_set_current_user($manager_id);
        $edits=tune(100+($i%2),80-($i%2));
        wp_set_current_user(0);
        $ids=wc_get_product_ids_on_sale();
        sort($ids,SORT_NUMERIC);
        $rows=[];
        foreach ($ids as $id) {
            $rows[]=[(int)$id,(string)get_post_meta($id,'_sku',true),(int)get_post_meta($id,'_price',true)];
        }
        $editions[]=['rows'=>$rows,'edits'=>$edits,'clock'=>(int)floor(microtime(true)*1000)];
    }
    $one=read_page(['page'=>1]);
    $two=read_page(['page'=>2]);
    $direct=read_page(['include'=>implode(',',array_diff(range(10,35),[13]))]);
    ow_reply(compact('one','two','direct','editions'));
}
if (null !== $input['job']) {
    $edge=$input['job'];
    if (!in_array($edge,['start','end'],true)) exit(1);
    [$id,$due]=ow_sale_job($pid,$edge);
    if ($due>time()) exit(1);
    $before=get_post_meta($pid,'_price',true);
    wp_set_current_user(0);
    $count=did_action('woocommerce_update_product');
    ActionScheduler::runner()->process_action($id,'Catchup test');
    if (ActionScheduler::store()->get_status($id)!==ActionScheduler_Store::STATUS_COMPLETE) exit(1);
    ow_reply(['edge'=>$edge,'due'=>$due,'saved'=>(int)get_post_meta($pid,'_price',true),
        'was'=>(int)$before,'updates'=>did_action('woocommerce_update_product')-$count]);
}
$start=$input['start'];
if (!is_int($start) || $start<=time() || $start>time()+180 || $pid<12) exit(1);
$p->set_sale_price($pid===12?'97501':'97500');
$p->set_date_on_sale_from($start);
$p->set_date_on_sale_to($start+7);
$p->save();
ow_reply(['jobs'=>[ow_sale_job($pid,'start')[1],ow_sale_job($pid,'end')[1]],
    'regular'=>(int)get_post_meta($pid,'_price',true)]);

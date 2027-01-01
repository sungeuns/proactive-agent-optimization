<?php
// Loaded only by a temporary bootstrap in the local CLI fixture.
if (PHP_SAPI!=='cli' || !defined('ABSPATH') || ABSPATH!==getenv('OW_LAB').'/wordpress/') exit(1);
require_once __DIR__.'/woo/store_return.php';
require_once __DIR__.'/woo/hooks.php';
require_once __DIR__.'/woo/rest.php';

function aw_ms(): int { return (int)floor(microtime(true)*1000); }

function aw_get(string $path, array $filters=[]): array {
    $req=new WP_REST_Request('GET','/wc/'.$path);
    $req->set_query_params($filters);
    $res=rest_do_request($req);
    if ($res->get_status()!==200) throw new RuntimeException('Failed GET '.$path);
    return json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
}

function aw_back(string $sku): array {
    global $wpdb;
    $p=sr_product($sku);
    $id=$p->get_id();
    $data=aw_get('v3/products/'.$id);
    if ($data['sku']!==$sku || $id!==$data['id']) exit(1);
    $jobs=[];
    foreach (['start','end'] as $edge) {
        $pending=as_get_scheduled_actions([
            'hook'=>"wc_product_{$edge}_scheduled_sale",'args'=>['product_id'=>$id],
            'group'=>'woocommerce-sales','status'=>ActionScheduler_Store::STATUS_PENDING,
            'per_page'=>2,
        ],'ids');
        if ($pending) $jobs[$edge]=ow_sale_job($id,$edge);
    }
    $index=$wpdb->get_row($wpdb->prepare(
        "SELECT min_price,onsale FROM {$wpdb->prefix}wc_product_meta_lookup WHERE product_id=%d",$id),ARRAY_A);
    if (!$index) exit(1);
    return ['id'=>$id,'admin'=>(int)$data['price'],'sale'=>$data['sale_price'],
            'from'=>$data['date_on_sale_from_gmt'],'to'=>$data['date_on_sale_to_gmt'],
            'view'=>(int)$p->get_price(),'edit'=>(int)$p->get_price('edit'),
            'stored'=>(int)get_post_meta($id,'_price',true),
            'index'=>[(int)$index['min_price'],(bool)$index['onsale']],'pending'=>(object)$jobs];
}

function aw_guest(string $sku): array {
    $id=sr_product($sku)->get_id();
    $row=aw_get('store/v1/products/'.$id);
    if (get_current_user_id()!==0 || $row['sku']!==$sku || $row['id']!==$id
        || $row['prices']['currency_code']!=='KRW' || $row['prices']['currency_minor_unit']!==0) exit(1);
    return ['id'=>$id,'price'=>(int)$row['prices']['price'],'active'=>$row['on_sale'],
            'description'=>$row['description']];
}

function aw_run(array $input): array {
    $op=$input['op'];
    if ($op==='job') {
        $sku=$input['sku'];
        $id=sr_product($sku)->get_id();
        $edge=$input['edge'];
        if (!in_array($sku,['P-MICRO','P-BOTH'],true) || !in_array($edge,['start','end'],true)) exit(1);
        [$job,$due]=ow_sale_job($id,$edge);
        $events=[];
        add_action("wc_product_{$edge}_scheduled_sale",static function($arg) use ($id,&$events){
            if ((int)$arg!==$id) exit(1);
            $events[]=aw_ms();
        },99);
        $begin=aw_ms();
        if ($begin<$due*1000) throw new RuntimeException('Not due yet');
        ActionScheduler::runner()->process_action($job,'Local offline lab');
        $finish=aw_ms();
        $status=ActionScheduler::store()->get_status($job);
        return compact('sku','edge','job','due','begin','events','finish','status');
    }
    if ($op==='pulse') {
        $sku='P-PLAIN';
        $begin=aw_ms();
        $row=aw_guest($sku);
        $cart=offerwatch_rest($row['id'],[]);
        $finish=aw_ms();
        return compact('begin','row','cart','finish');
    }
    if ($op==='list') {
        $out=[];
        $base=['per_page'=>30];
        if (!empty($input['ids'])) $base=['per_page'=>count($input['ids']),'include'=>$input['ids']];
        foreach (['all'=>[],'sale'=>['on_sale'=>'true'],'budget'=>['max_price'=>'98000']] as $name=>$query) {
            $rows=aw_get('store/v1/products',$base+$query);
            if (isset($base['include'])) {
                $out['query'][$name]=http_build_query($base+$query);
                $out['found'][$name]=array_column($rows,'id');
            }
            $found=[];
            foreach ($rows as $r) {
                if (in_array($r['sku'],$input['skus'],true)) {
                    $found[$r['sku']]=[(int)$r['prices']['price'],$r['on_sale']];
                }
            }
            $out[$name]=(object)$found;
        }
        if (get_current_user_id()!==0) exit(1);
        return $out;
    }
    if ($op==='guest') return array_map('aw_guest',$input['skus']);
    $identity=sr_select('manager');
    if ($op==='put') {
        $out=[];
        foreach ($input['items'] as $sku=>$params) {
            if (array_diff(array_keys($params),['description','sale_price','date_on_sale_from_gmt','date_on_sale_to_gmt'])
                || !in_array($params['sale_price'],['97000',''],true)
                || strlen($params['description'] ?? '')>1024) exit(1);
            $out[$sku]=sr_write(sr_product($sku),$params);
        }
        return compact('identity','out');
    }
    if ($op==='back') return array_map('aw_back',$input['skus']);
    exit(1);
}

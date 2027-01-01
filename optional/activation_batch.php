<?php
// Isolated scheduled activation. No HTTP transport, public site or customer session.
require_once __DIR__.'/woo/patch.php';
require_once __DIR__.'/woo/hooks.php';
require_once __DIR__.'/woo/rest.php';
offerwatch_patch_guard();
if (!WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()!==0) exit(1);

function ab_product(int $i): WC_Product {
    if ($i<1 || $i>100) exit(1);
    $sku=sprintf('START-%03d',$i);
    $p=wc_get_product(wc_get_product_id_by_sku($sku));
    if (!$p || $p->get_sku()!==$sku || !$p->is_type('simple') || $p->get_regular_price()!=='150000') exit(1);
    return $p;
}

function ab_read(string $suffix, array $params): array {
    $req=new WP_REST_Request('GET','/wc/store/v1/products'.$suffix);
    $req->set_query_params($params);
    $res=rest_do_request($req);
    if ($res->get_status()!==200) throw new RuntimeException('Missing local product');
    $res=rest_filter_response_fields($res,rest_get_server(),$req);
    $blob=wp_json_encode($res->get_data());
    return [json_decode($blob,true,32,JSON_THROW_ON_ERROR),strlen($blob)];
}

function ab_run(array $input): array {
    $op=$input['op'];
    if ($op==='prepare') {
        $begin=time()+24;
        $end=$begin+180;
        update_option('woocommerce_coming_soon','no');
        $rows=[];
        foreach(range(1,100) as $i){
            $p=ab_product($i);
            $p->set_sale_price($i%10===9?'98001':'97000');
            $p->set_date_on_sale_from($begin);
            $p->set_date_on_sale_to($end);
            $p->save();
            [$job,$due]=ow_sale_job($p->get_id(),'start');
            if ($due!==$begin) throw new RuntimeException('Wrong scheduled time');
            $rows[]=[$i,$p->get_id(),$job,$due];
        }
        return compact('begin','end','rows');
    }
    if ($op==='advance') {
        [$lo,$hi]=match($input['count']) {1=>[1,1],10=>[2,10],100=>[11,100]};
        $events=[];
        foreach(range($lo,$hi) as $i){
            $id=ab_product($i)->get_id();
            [$job,$due]=ow_sale_job($id,'start');
            if (time()<$due) throw new RuntimeException('Too early');
            ActionScheduler::runner()->process_action($job,'OfferWatch timing lab');
            $events[]=[$i,$job,ActionScheduler::store()->get_status($job)];
        }
        return $events;
    }
    if ($op==='quote') return offerwatch_rest(ab_product($input['item'])->get_id(),[]);
    if ($op!=='read') exit(1);
    $fields='id,sku,type,prices,is_purchasable,is_in_stock,is_on_backorder';
    $args=['_fields'=>$fields];
    $mode=$input['mode'];
    $ids=$input['ids'];
    if (count($ids)!==100 || count(array_unique($ids))!==100 || min($ids)<1) exit(1);
    $begin=hrtime(true);
    $calls=$bytes=0;
    if ($mode==='single'){
        $values=[];
        foreach($ids as $id) {
            [$value,$length]=ab_read('/'.(int)$id,$args);
            $values[]=$value;
            $calls++;
            $bytes+=$length;
        }
    }else{
        $args+=['per_page'=>100,'include'=>implode(',',$ids)];
        $args+=match($mode){
            'ids'=>[], 'sale'=>['on_sale'=>'true'], 'budget'=>['max_price'=>'98000'],
        };
        [$values,$bytes]=ab_read('',$args);
        $calls=1;
    }
    $elapsed_us=intdiv(hrtime(true)-$begin,1000);
    return compact('mode','calls','bytes','elapsed_us','values');
}

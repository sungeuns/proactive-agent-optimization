<?php
/** Only the local fixture and its standard WooCommerce product reads. */
require_once __DIR__.'/variant_catalog.php';
offerwatch_patch_guard();

function fg_meter($input) {
    global $wpdb;
    $n=$input['size'];
    vc_require(in_array($n,[4,31,100,101,240],true));
    switch ($input['op']) {
        case 'reset':
            update_option('woocommerce_hide_out_of_stock_items','no');
            return ['ready'=>true];
        case 'create':
            $fresh=vc_create($n);
            $p=wc_get_product($fresh['ids'][$n]);
            $p->set_regular_price('150000');
            $p->set_price('150000');
            $p->save();
            WC_Product_Variable::sync($fresh['parent']);
            return $fresh;
        case 'change':
            vc_require(in_array($input['stage'],['sale','hidden'],true));
            return vc_change($n,$input['stage']);
        case 'first':
            $v=wc_get_product(wc_get_product_id_by_sku("V$n-1"));
            $v->set_regular_price('100001');
            $v->set_price('100001');
            $v->save();
            WC_Product_Variable::sync($v->get_parent_id());
            return ['sku'=>$v->get_sku()];
        case 'read': break;
        default: throw new RuntimeException('Unknown lab step');
    }
    $id=$input['id'];
    $args=$input['args'];
    vc_require(is_int($id) && $id>=0 && is_array($args));
    vc_require(!array_diff(array_keys($args),['type','parent','per_page','orderby','order','page','include','max_price','_fields']));
    $path='/wc/store/v1/products'.($id?"/$id":'');
    $request=new WP_REST_Request('GET',$path);
    $request->set_query_params($args);
    $start=$wpdb->num_queries;
    $reply=rest_do_request($request);
    $reply=rest_filter_response_fields($reply,rest_get_server(),$request);
    $data=$reply->get_data();
    $body=wp_json_encode($data);
    $data=json_decode($body,true,64,JSON_THROW_ON_ERROR);
    $queries=$wpdb->num_queries-$start;
    $status=$reply->get_status();
    $headers=array_change_key_case($reply->get_headers(),CASE_LOWER);
    $total=$headers['x-wp-total']??null;
    $pages=$headers['x-wp-totalpages']??null;
    $rows=[];
    $children=[];
    if ($status===200) {
        foreach (($id?[$data]:$data) as $v) {
            vc_require($v['prices']['currency_code']==='KRW' && $v['prices']['currency_minor_unit']===0);
            vc_require(is_string($v['prices']['price']) && ctype_digit($v['prices']['price']));
            vc_require($v['type']==='variation' || ($id && $v['type']==='variable'));
            $rows[]=[$v['id'],$v['parent'],$v['sku'],(int)$v['prices']['price'],$v['is_in_stock'],
                     $v['is_purchasable'],$v['is_on_backorder'],$v['on_sale']];
            if ($v['type']==='variable') {
                $children=array_column($v['variations'],'id');
                foreach ($v['variations'] as $child) {
                    vc_require(!isset($child['prices']) && !isset($child['is_in_stock']));
                }
            }
        }
    }
    return ['status'=>$status,'rows'=>$rows,'children'=>$children,'bytes'=>strlen($body),
        'queries'=>$queries,'startup'=>$start,'total'=>$total,'pages'=>$pages,
        'error'=>$status===200?null:($data['code']??'unknown')];
}

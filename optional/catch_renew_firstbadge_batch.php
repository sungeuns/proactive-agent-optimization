<?php
// Runs inside the temporary CLI store after the same local-only guards as manual.php.
first_ok(PHP_SAPI==='cli' && $role==='badge' && $op==='batch');
$action = $input['action'];
if ($action==='catalog') {
    first_user();
    $ids=[$id];
    foreach (range(1,23) as $n) {
        $product = new WC_Product_Simple();
        $product->set_sku('OW-D'.$n);
        $product->set_name($p->get_name().' '.$n);
        $product->set_short_description($p->get_short_description());
        $product->set_description($p->get_description());
        $product->set_status('publish');
        $product->set_regular_price((string)(105000+$n));
        $product->set_price((string)(105000+$n));
        $product->set_tax_status('none');
        $product->set_virtual(true);
        $product->set_stock_status('instock');
        $ids[]=$product->save();
    }
    first_ok(count(array_unique($ids))===24);
    ow_reply(['ids'=>$ids]);
}
if ($action==='record' || $action==='mixed') {
    first_user();
    require_once WC_ABSPATH.'includes/admin/meta-boxes/class-wc-meta-box-product-data.php';
    $field='ow_firstbadge_consent';
    foreach ($input['paths'] as $n=>$path) {
        $pid=wc_get_product_id_by_sku('OW-D'.($n?:''));
        $product=wc_get_product($pid);
        first_ok($pid && $product && (int)$product->get_price()===$path[0]);
        if ($action==='mixed' && $n===1) {
            $product->set_stock_status('outofstock');
            first_ok($product->save()===$pid);
            break;
        }
        $_POST=['product-type'=>'simple','_regular_price'=>(string)$path[0],
            '_virtual'=>'yes','_tax_status'=>'none','_stock_status'=>'instock',
            $field.'_nonce'=>wp_create_nonce($field.'_'.$pid)];
        if ($action==='record') $_POST[$field]='yes';
        WC_Meta_Box_Product_Data::save($pid,get_post($pid));
        $_POST=[];
        first_ok((bool)get_post_meta($pid,'_ow_firstbadge_history',true)===($action==='record'));
        if ($action==='mixed') continue;
        foreach (array_slice($path,1) as $amount) {
            $product=wc_get_product($pid);
            $product->set_regular_price((string)$amount);
            $product->set_price((string)$amount);
            first_ok($product->save()===$pid);
        }
    }
    ow_reply(['saved'=>true]);
}
first_ok($action==='read' && !get_current_user_id());
$one=$input['one'];
$request=new WP_REST_Request('GET','/wc/store/v1/products'.($one?'/'.$one:''));
$params=$one?[]:['per_page'=>$input['size'],'page'=>$input['page'],'orderby'=>'id','order'=>'asc'];
if ($input['thin']) $params['_fields']='id,sku,prices,is_in_stock,is_purchasable,extensions';
$request->set_query_params($params);
$res=rest_do_request($request);
first_ok($res->get_status()===200 && !get_current_user_id());
$server=rest_get_server();
$res=apply_filters('rest_post_dispatch', $res,$server,$request);
$body=wp_json_encode($server->response_to_data($res,false));
first_ok(is_string($body) && strlen($body)>2);
ow_reply(['body'=>$body]);

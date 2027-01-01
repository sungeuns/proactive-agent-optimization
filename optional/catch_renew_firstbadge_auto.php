<?php
// Test actions use WordPress roles and the WooCommerce product data save handler.
first_ok($op==='auto' && $role==='badge' && PHP_SAPI==='cli');
$action=$input['action'];
$file='offerwatch-firstbadge/offerwatch-firstbadge.php';
if (in_array($action,['activate','deactivate'],true)) {
    first_user();
    require_once ABSPATH.'wp-admin/includes/plugin.php';
    if ($action==='activate'){
        $result=activate_plugin($file);
        first_ok(!is_wp_error($result));
    } else deactivate_plugins($file);
    ow_reply(['active'=>is_plugin_active($file)]);
}
if ($action==='edit'){
    first_user();
    require_once WC_ABSPATH.'includes/admin/meta-boxes/class-wc-meta-box-product-data.php';
    $field='ow_firstbadge_consent';
    $state=$input['state'];
    $_POST=['product-type'=>'simple','_regular_price'=>(string)$p->get_price(),
        '_virtual'=>'yes','_tax_status'=>'none','_stock_status'=>'instock',
        $field.'_nonce'=>$state==='bad'?'invalid':wp_create_nonce($field.'_'.$id)];
    if ($state!=='disable') $_POST[$field]='yes';
    if ($state==='guest') wp_set_current_user(0);
    WC_Meta_Box_Product_Data::save($id,get_post($id));
    $stored=get_post_meta($id,'_ow_firstbadge_history',true);
    ow_reply(['saved'=>!empty($stored),'price'=>(int)wc_get_product($id)->get_price()]);
}
if ($action==='form'){
    first_user();
    $GLOBALS['post']=get_post($id);
    $GLOBALS['thepostid']=$id;
    $GLOBALS['product_object']=$p;
    require_once WC_ABSPATH.'includes/admin/wc-meta-box-functions.php';
    ob_start();
    do_action('woocommerce_product_options_general_product_data');
    $form=ob_get_clean();
    ow_reply(['label'=>str_contains($form,'공개 가격 기록'),'nonce'=>str_contains($form,'ow_firstbadge_consent_nonce'),
        'checked'=>preg_match('/<input[^>]+id="ow_firstbadge_consent"[^>]+checked/s',$form)===1]);
}
if ($action==='second'){
    $second=new WC_Product_Simple();
    $second->set_name('Second');
    $second->set_sku('OW-Z');
    $second->set_status('publish');
    $second->set_price('89000');
    $second->set_regular_price('89000');
    $second->set_tax_status('none');
    $other=$second->save();
    $res=rest_do_request(new WP_REST_Request('GET','/wc/store/v1/products/'.$other));
    $doc=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
    first_ok($res->get_status()===200 && $doc['sku']==='OW-Z');
    ow_reply(['published'=>!empty($doc['extensions']['offerwatch-firstbadge'])]);
}
if ($action==='private'){
    first_ok(wp_update_post(['ID'=>$id,'post_status'=>'draft'])===$id);
    $res=rest_do_request(new WP_REST_Request('GET','/wc/store/v1/products/'.$id));
    $data=['status'=>$res->get_status(),'saved'=>!empty(get_post_meta($id,'_ow_firstbadge_history',true))];
    first_ok(wp_update_post(['ID'=>$id,'post_status'=>'publish'])===$id);
    ow_reply($data);
}
if ($action==='stock'){
    $p->set_stock_status($input['yes']?'instock':'outofstock');
    first_ok($p->save()===$id);
    ow_reply(['stock'=>wc_get_product($id)->is_in_stock()]);
}
exit(1);

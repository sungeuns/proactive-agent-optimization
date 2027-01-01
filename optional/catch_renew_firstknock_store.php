<?php
// Only loaded in the temporary WordPress CLI harness.
first_ok(PHP_SAPI==='cli' && $op==='knock' && $role==='badge');
$action=$input['action'];
if ($action==='secondary') {
    first_user();
    $z=new WC_Product_Simple();
    $z->set_sku('OW-X');
    $z->set_name('같은 매장의 다른 상품');
    $z->set_status('publish');
    $z->set_regular_price('91000');
    $z->set_price('91000');
    $z->set_stock_status('instock');
    $z->set_tax_status('none');
    $z->set_virtual(true);
    ow_reply(['id'=>$z->save()]);
}
if ($action==='move') {
    first_user();
    if (!empty($input['fault'])) {
        add_filter('upload_dir',static function($dir){
            $dir['error']='Write fault for the test only';
            return $dir;
        });
    }
    $p->set_price((string)$input['price']);
    $p->set_regular_price((string)$input['price']);
    first_ok($p->save()===$id);
    ow_reply(['price'=>(int)$p->get_price(),'error'=>(bool)get_option('ow_firstknock_write_failed')]);
}
if ($action==='active') {
    ow_reply(['enrolled'=>(bool)OfferWatch\FirstKnock\enrolled($id)]);
}
exit(1);

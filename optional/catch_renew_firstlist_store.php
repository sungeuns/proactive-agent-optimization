<?php
// Only loaded in the temporary WordPress CLI harness.
first_ok(PHP_SAPI==='cli' && $op==='knock' && $role==='badge');
$action=$input['action'];
if ($action==='secondary') {
    first_user();
    $new_id=wp_insert_post(['post_type'=>'product','post_title'=>'Other','post_status'=>'publish','import_id'=>$id+64]);
    first_ok($new_id===$id+64);
    $z=new WC_Product_Simple($new_id);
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
if ($action==='repeat') {
    first_user();
    first_ok(OfferWatch\FirstList\enrolled($id) && $input['count']<=4097);
    $begin=(int)(microtime(true)*1000);
    for ($i=0;$i<$input['count'];++$i) {
        if($input['raw']) {
            OfferWatch\FirstList\signal($id);
        } else {
            $price=$p->get_price()==='90001'?'90002':'90001';
            $p->set_regular_price($price);
            $p->set_price($price);
            first_ok($p->save()===$id);
        }
    }
    first_ok(!get_option('ow_firstlist_write_failed'));
    ow_reply(['count'=>$input['count'],'begin'=>$begin,'end'=>(int)(microtime(true)*1000),'raw'=>$input['raw']]);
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
    ow_reply(['price'=>(int)$p->get_price(),'error'=>(bool)get_option('ow_firstlist_write_failed')]);
}
if ($action==='active') {
    ow_reply(['enrolled'=>(bool)OfferWatch\FirstList\enrolled($id)]);
}
exit(1);

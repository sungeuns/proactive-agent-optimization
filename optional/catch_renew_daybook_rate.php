<?php
// Specific to the disposable store. Reads only the fixture's regional flat rate.
if ($path==='lab-quote' && ($_SERVER['HTTP_X_OW_VIEW']??'')==='daily') {
    header_register_callback(static function(){
        foreach (['Set-Cookie','Cart-Token','Nonce','Nonce-Timestamp','X-WP-Nonce'] as $n) header_remove($n);
        header('Cache-Control: private, no-store');
    });
    shelf_need($_SERVER['REQUEST_METHOD']==='POST' && (int)$_SERVER['CONTENT_LENGTH']<128);
    $data=json_decode(file_get_contents('php://input'),true,4,JSON_THROW_ON_ERROR);
    shelf_need(array_keys($data)===['sku','zone'] && $data['zone']==='63122' &&
        ($data['sku']==='*'||preg_match('/^RP-(0[1-9]|1[0-2])$/D',$data['sku'])));
    $ids=get_option('shelf_ids');
    $flat=get_option(get_option('shelf_rates')[$data['zone']]);
    shelf_need($flat['cost']==='4000' && $flat['tax_status']==='none');
    $rows=[];
    $keys=$data['sku']==='*'?array_map(static fn($n)=>sprintf('RP-%02d',$n),range(1,12)):[$data['sku']];
    foreach ($keys as $sku) {
        $p=wc_get_product($ids[$sku]);
        shelf_need($p->get_sku()===$sku && $p->get_type()==='simple' &&
            $p->get_status()==='publish'&&$p->get_tax_status()==='none'&&$p->needs_shipping());
        $rows[]=[$sku,(int)$p->get_price(),(int)$flat['cost'],(int)($p->is_in_stock()&&$p->is_purchasable())];
    }
    header('Content-Type: application/json');
    echo wp_json_encode(['shop'=>'Demo','zone'=>$data['zone'],'currency'=>'KRW','rows'=>$rows]);
    exit;
}

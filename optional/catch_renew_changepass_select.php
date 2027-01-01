<?php
// The same loopback guard protects both origin arms; no display in this study.
if (in_array($input['cp']??'', ['single','choose'],true)){
    require_once '/lab/tools/offerwatch_renew_changepass.php';
    require_once '/lab/tools/offerwatch_renew_changepass_select.php';
    $ids=get_option('shelf_ids');
    $fees=[];
    $extra=get_option('shelf_extra');
    foreach($ids as $sku=>$unused) $fees[$sku]=(int)($sku===$extra);
    $shipping=(int)get_option(get_option('shelf_rates')['04524'])['cost'];
    $state=get_option('ow_demo_pass');
    $prior=$input['prior']?get_option('ow_demo_prior'):$state;
    $live=\OfferWatch\ChangePass\observe($ids,$shipping,$fees);
    $at=shelf_now();
    [$new,$reply]=\OfferWatch\ChangePass\selectReply($prior,$live,$state['head']['scope'],
      array_keys($ids),$state['head']['seq']+1,$at,true,$input['cp']==='choose');
    // Each paired read starts from the same immutable checkpoint.
    header('Content-Type: application/json');
    echo wp_json_encode($reply);
    exit;
}

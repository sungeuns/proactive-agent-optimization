<?php
// In the shelf lab only, after local installation guards.
if ($input['op']==='revision') ow_reply(['revision'=>(int)get_option('charge_number')]);
if ($input['op']==='fee') {
    $old=get_option('charge_number',0);
    $fee=$input['fee'];
    shelf_need(in_array($fee,[0,1,500,1000,1001],true));
    update_option('charge_number',(int)$old+1);
    update_option('charge_fee',$fee);
    update_option('shelf_extra',$fee>0?'OW-F':'');
    ow_reply(['revision'=>(int)get_option('charge_number'),'fee'=>(int)get_option('charge_fee'),
       'sku'=>'OW-F','zone'=>'04524','quantity'=>1,'at'=>shelf_now()]);
}

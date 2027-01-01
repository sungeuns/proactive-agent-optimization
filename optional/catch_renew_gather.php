<?php
// Loaded only inside the original ephemeral shelf CLI guards.
if ($input['op']==='gather'){
    $risk=$input['active'];
    shelf_need(is_bool($risk) && get_option('shelf_extra')===($risk?'':'OW-F'));
    $began=shelf_now();
    if ($risk) {
        wc_reserve_stock_for_order(wc_get_order(get_option('shelf_drafts')['OW-C']));
    } else {
        shelf_release();
    }
    update_option('shelf_extra',$risk?'OW-F':'');
    $at=shelf_now();
    $held=wc_get_held_stock_quantity(wc_get_product(get_option('shelf_ids')['OW-C']));
    shelf_need((int)$held===(int)$risk);
    ow_reply(['began'=>$began,'at'=>$at,'version'=>2,'changes'=>['OW-C','OW-F'],
        'held'=>(int)$held,'fee'=>(int)(get_option('shelf_extra')==='OW-F')]);
}

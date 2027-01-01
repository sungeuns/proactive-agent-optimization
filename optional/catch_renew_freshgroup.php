<?php
// Internal catalogue-revision experiment, under the existing isolated lab guard.
if (isset($input['cp'])) {
    shelf_need(in_array($input['cp'], ['mark','proof'],true));
    if ($input['cp']==='mark') {
        shelf_need(is_int($input['rev']) && $input['rev']>0);
        update_option('ow_fg_public_rev',$input['rev'],false);
    }
    header('Content-Type: application/json');
    echo wp_json_encode(['revision'=>(int)get_option('ow_fg_public_rev'),'at'=>shelf_now()]);
    exit;
}

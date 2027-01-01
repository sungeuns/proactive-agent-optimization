<?php
// Injected into the existing blocked-network, single-writer loopback fixture only.
if (isset($input['cp'])) {
    require_once '/lab/tools/offerwatch_renew_changepass.php';
    $op=$input['cp'];
    $state=get_option('ow_demo_pass');
    if (in_array($op,['start','next','gap','blind'],true)) {
        $ids=get_option('shelf_ids');
        $zone=get_option('shelf_rates')['04524'];
        $shipping=(int)get_option($zone)['cost'];
        $extra=get_option('shelf_extra');
        $fees=[];
        foreach($ids as $sku=>$unused) $fees[$sku]=(int)($sku===$extra);
        $rows=\OfferWatch\ChangePass\observe($ids,$shipping,$fees);
        if ($op==='blind') foreach($rows as &$blind) {
            $blind[2]=0;
            $blind[4]=0;
        }
        unset($blind);
        $at=shelf_now();
        if($op==='start'){
            $state=\OfferWatch\ChangePass\start($input['scope'],array_keys($ids),1,$at,$input['until'],$rows);
        }else{
            $state=\OfferWatch\ChangePass\advance($state,$state['base']['scope'],array_keys($ids),
                $state['head']['seq']+($op==='gap'?2:1),$at,$rows,true);
        }
        shelf_need(update_option('ow_demo_pass',$state,false));
        if($op==='start'||$state['head']['seq']===2) update_option('ow_demo_prior',$state,false);
        $result=$state['head'];
    }else{
        $view=($input['prior']??false)?get_option('ow_demo_prior'):$state;
        $result=match ($op) {
            'head'=>$state['head'],
            'bits'=>$view['signal'],
            'patch'=>\OfferWatch\ChangePass\patchRows($view),
            'board'=>['head'=>$view['head'],'rows'=>$view['rows']],
            default=>throw new RuntimeException('Unknown trial arm')
        };
    }
    header('Content-Type: application/json');
    echo wp_json_encode($result);
    exit;
}

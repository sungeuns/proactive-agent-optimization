<?php
// Dedicated disposable CLI fixture. The original guarded Woo recipe registers
// both display and calculation callbacks. Supply no orders to its own driver.
$role='read';
$orders=[];
global $ids,$counts;
ob_start();
require __DIR__.'/catch_renew_offercheck_woo.php';
ob_end_clean();
oc_need(count($caps)===128 && in_array($start,[0,32,64,96],true));
$counts=[0,0];
add_filter('rest_request_after_callbacks',static function($response,$handler,$request) use (&$counts) {
    $path=$request->get_route();
    if ($path===OC_PATH && $request->get_method()==='GET') ++$counts[0];
    if ($path===OC_PATH.'/add-item' && $request->get_method()==='POST') ++$counts[1];
    return $response;
},10,3);

function qp_one(bool $reverse=false): int {
    global $ids,$counts;
    $counts=[0,0];
    $row=oc_cart($ids,$reverse ? [[1,1],[0,2]] : [[0,2],[1,1]]);
    oc_need($counts===[2,2] && array_column($row['lines'],0)===[2,1] &&
        array_sum(array_column($row['lines'],2))===$row['total']);
    return $row['total'];
}
function qp_flag(int $cap, int $amount, ?int $previous): string {
    if ($amount>$cap) return '0';
    return $previous!==null && $previous>$cap ? '2':'1';
}
function qp_shared(array $caps, ?int $previous): array {
    global $counts;
    $marks='';
    $ns=[];
    $begin=hrtime(true);
    $amount=qp_one();
    foreach ($caps as $i=>$cap) {
        $marks.=qp_flag($cap,$amount,$previous);
        if (in_array($i,[0,7,63,127],true)) $ns[]=hrtime(true)-$begin;
    }
    return compact('amount','marks','ns','counts');
}
function qp_individual(array $caps, array $previous): array {
    global $counts;
    $records=[];
    foreach ($caps as $i=>$cap) {
        $begin=hrtime(true);
        $amount=qp_one();
        $mark=qp_flag($cap,$amount,$previous[$i]);
        $records[]=[hrtime(true)-$begin,$amount,$mark,...$counts];
    }
    return $records;
}

$reference=qp_one(true);
if ($first) $shared=qp_shared($caps,$previous);
$individual=qp_individual(array_slice($caps,$start,32),$own);
if (!$first) $shared=qp_shared($caps,$previous);
oc_need(!get_current_user_id() && WC()->cart->is_empty() && $text===$label());
echo json_encode(compact('reference','units','text','shared','individual','first'),
    JSON_THROW_ON_ERROR|JSON_UNESCAPED_UNICODE);

<?php
// Synthetic catalog only. The actual WooCommerce product CSV exporter runs unmodified.
if (PHP_SAPI!=='cli' || $role!=='lead_woo' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();

function lead_product(string $sku): WC_Product {
    $p=wc_get_product(wc_get_product_id_by_sku($sku));
    if (!$p || $p->get_sku('edit')!==$sku || !$p->is_type(['simple','variation'])) exit(1);
    return $p;
}
function lead_sale(string $sku,int $amount,?int $from,?int $to): int {
    $p=lead_product($sku);
    $p->set_sale_price((string)$amount);
    $p->set_date_on_sale_from($from);
    $p->set_date_on_sale_to($to);
    return $p->save();
}
$op=$input['op'];
if ($op==='cart') {
    // Try even the negative controls, without applying the project's prior eligibility filter.
    $pid=$input['id']??0;
    if (!is_int($pid) || $pid<10 || $pid>37) exit(1);
    $nonce=null;
    $request=static function(string $route,?array $body=null) use (&$nonce) {
        $r=new WP_REST_Request($body===null?'GET':'POST','/wc/store/v1/cart'.$route);
        if ($body!==null) {
            if (!$nonce) exit(1);
            $r->set_header('Nonce',$nonce);
            $r->set_header('Content-Type','application/json');
            $r->set_body(wp_json_encode($body));
        }
        $res=rest_do_request($r);
        $nonce=$res->get_headers()['Nonce']??null;
        $result=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
        if (!in_array($res->get_status(),[200,201],true) || !empty($result['errors'])) {
            if ($route!=='/add-item') exit(1);
            ow_reply(['status'=>'rejected','code'=>$res->get_status(),
                'error'=>$result['code']??($result['errors'][0]['code']??'unknown')]);
        }
        return $result;
    };
    $empty=$request('');
    if (!empty($empty['items']) || !empty($empty['coupons'])) exit(1);
    $address=['country'=>'KR','postcode'=>'04524','state'=>'','city'=>''];
    $request('/update-customer',['shipping_address'=>$address,'billing_address'=>$address]);
    $cart=$request('/add-item',['id'=>$pid,'quantity'=>1]);
    if (count($cart['items'])!==1 || $cart['items'][0]['quantity']!==1 ||
        !empty($cart['coupons']) || get_current_user_id()) exit(1);
    $line=$cart['items'][0];
    $totals=$cart['totals'];
    ow_reply(['status'=>'added','id'=>$line['id'],'sku'=>$line['sku']??null,
        'currency'=>$totals['currency_code'],'decimals'=>$totals['currency_minor_unit'],
        'unit'=>(int)$line['totals']['line_total'],'shipping'=>(int)$totals['total_shipping'],
        'fee'=>(int)$totals['total_fees'],'tax'=>(int)$totals['total_tax'],
        'total'=>(int)$totals['total_price']]);
}
if ($op==='guest') {
    $r=new WP_REST_Request('GET','/wc/store/v1/products');
    $r->set_param('per_page',100);
    $res=rest_do_request($r);
    $items=[];
    foreach (json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR) as $row) {
        $items[$row['id']]=[
            'price'=>$row['prices']['price']??null,'on_sale'=>$row['on_sale']??null,
            'sku'=>$row['sku']??null,'in_stock'=>$row['is_in_stock']??null,
            'backorder'=>$row['is_on_backorder']??null,'buy'=>$row['is_purchasable']??null,
        ];
    }
    ow_reply(['code'=>$res->get_status(),'items'=>$items,'currency'=>$row['prices']['currency_code']??null,
        'requires_password'=>post_password_required(23)]);
}
if ($op==='prepare') {
    if (get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
    $id=wp_insert_user(['user_login'=>'lead-manager','role'=>'shop_manager','user_pass'=>bin2hex(random_bytes(24))]);
    if (is_wp_error($id)) exit(1);
    update_option('woocommerce_coming_soon','no');
}
$manager=get_user_by('login','lead-manager');
if (!$manager) exit(1);
wp_set_current_user($manager->ID);
if (!current_user_can('edit_products') || !current_user_can('export') || !current_user_can('manage_woocommerce')) {
    throw new RuntimeException('Missing shop-manager exporter capabilities');
}
if ($op==='prepare') {
    foreach (['LEAD-QTY','LEAD-BACK','LEAD-OUT'] as $sku) {
        $p=lead_product($sku);
        $p->set_manage_stock(true);
        $p->set_stock_quantity($sku==='LEAD-QTY'?1:0);
        if ($sku==='LEAD-BACK') $p->set_backorders('notify');
        $p->save();
    }
    $p=lead_product('LEAD-HIDDEN');
    $p->set_catalog_visibility('hidden');
    $p->save();
    foreach (['PRIV'=>'private','DRAFT'=>'draft'] as $suffix=>$status) {
        $p=lead_product('LEAD-'.$suffix);
        $p->set_status($status);
        $p->save();
    }
    $p=lead_product('LEAD-MISS');
    $p->set_sku('');
    $p->save();
    $p=lead_product('LEAD-PASS');
    if (wp_update_post(['ID'=>$p->get_id(),'post_password'=>bin2hex(random_bytes(16))])!==$p->get_id()) exit(1);
    $p=lead_product('LEAD-NAME');
    $p->set_name('예시 조명, 연노랑');
    $p->save();
    ow_reply(['role'=>$manager->roles,'edit_products'=>current_user_can('edit_products'),'export'=>current_user_can('export'),'locale'=>get_locale()]);
}
if ($op==='sale') {
    $start=(new DateTimeImmutable('yesterday 03:04:05',wp_timezone()))->getTimestamp();
    $end=(new DateTimeImmutable('tomorrow 08:09:10',wp_timezone()))->getTimestamp();
    foreach (['LEAD-A'=>95000,'LEAD-B'=>97500,'LEAD-C'=>99000,'LEAD-E'=>99999,'LEAD-OUT'=>96000,
              'BED-QUEEN'=>95000] as $sku=>$amount) {
        lead_sale($sku,$amount,$start,$end);
    }
    WC_Product_Variable::sync(lead_product('BED-QUEEN')->get_parent_id());
    lead_sale('LEAD-FUTURE',91000,$end,$end+86400);
    lead_sale('LEAD-EXPIRED',91000,$start-86400,$start);
    lead_sale('LEAD-OPEN',92000,null,null);
    lead_sale('LEAD-END',92000,null,$end);
    lead_sale('LEAD-START',92000,$start,null);
    $p=lead_product('LEAD-SWAP');
    $p->set_sku('LEAD-NEW');
    $p->save();
    ow_reply(compact('start','end'));
}
if ($op==='fee-on' || $op==='fee-off') {
    $file=getenv('OW_LAB').'/lead-fee.flag';
    if ($op==='fee-on') file_put_contents($file,'trial');
    else unlink($file);
    ow_reply(['fee'=>is_file($file)?2200:0]);
}
if ($op==='unlock') {
    if (wp_update_post(['ID'=>23,'post_password'=>''])!==23) exit(1);
    ow_reply(['unlocked'=>true]);
}
if ($op==='jpy' || $op==='krw') {
    update_option('woocommerce_currency',strtoupper($op));
    ow_reply(['currency'=>get_woocommerce_currency()]);
}
if ($op==='edge') {
    $start=time()+5;
    $end=$start+6;
    lead_sale('LEAD-EDGE',95400,$start,$end);
    ow_reply(compact('start','end'));
}
if ($op==='export') {
    require_once WC_ABSPATH.'includes/export/class-wc-product-csv-exporter.php';
    $x=new WC_Product_CSV_Exporter();
    $x->set_filename('lead-'.bin2hex(random_bytes(6)).'.csv');
    if (!empty($input['small'])) {
        $x->set_product_ids_to_export(range(10,14));
        $x->set_columns_to_export(['id','type','sku','published','catalog_visibility','date_on_sale_from','date_on_sale_to','tax_status','stock_status','stock','backorders','sale_price','regular_price','shipping_class_id','parent_id']);
    }
    if (!$x->generate_file() || $x->get_percent_complete()<100) throw new RuntimeException('Missing CSV rows');
    $raw=$x->get_headers_row_file().$x->get_file();
    ow_reply(['csv'=>$raw,'bytes'=>strlen($raw),'sha256'=>hash('sha256',$raw),'at'=>time()]);
}
if ($op==='stored') {
    $out=[];
    foreach (get_posts(['post_type'=>['product','product_variation'],'post_status'=>['publish','private','draft'],
        'fields'=>'ids','numberposts'=>-1,'orderby'=>'ID','order'=>'ASC']) as $id) {
        $p=wc_get_product($id);
        $out[$id]=[
            'sku'=>$p->get_sku('edit'),'type'=>$p->get_type(),'parent'=>$p->get_parent_id(),
            'from'=>$p->get_date_on_sale_from('edit')?->getTimestamp(),
            'to'=>$p->get_date_on_sale_to('edit')?->getTimestamp(),
            'regular'=>$p->get_regular_price('edit'),'sale'=>$p->get_sale_price('edit'),
            'status'=>$p->get_status('edit'),'password'=>''!==get_post($id)->post_password,
            'stock_status'=>$p->get_stock_status('edit'),'stock'=>$p->get_stock_quantity('edit'),
        ];
    }
    ow_reply($out);
}
exit(1);

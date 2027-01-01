<?php
// Only invoked on the disposable CLI store. Future dates stay on the seller side.
function ow_one_search(array $ids, string $mode): array {
    $params = ['include'=>array_values($ids), 'per_page'=>count($ids),
        '_fields'=>$mode==='flag'?'sku,on_sale':($mode==='list'?'sku,prices.price':'sku')];
    if ($mode==='filter') $params['on_sale']='true';
    if ($mode==='max') $params['max_price']='110000';
    $req = new WP_REST_Request('GET', '/wc/store/v1/products');
    $req->set_query_params($params);
    $response = rest_do_request($req);
    if ($response->get_status()!==200) throw new RuntimeException('Unusable product list');
    $response = rest_filter_response_fields($response, rest_get_server(), $req);
    $rows = json_decode(wp_json_encode($response->get_data()),true,32,JSON_THROW_ON_ERROR);
    if (!array_is_list($rows) || count($rows)>count($ids)) throw new RuntimeException('Unusable list');
    foreach ($rows as $item) {
        if (!isset($ids[$item['sku']]) || count($item)!==count(explode(',',$params['_fields']))) {
            throw new RuntimeException('Unexpected projection');
        }
    }
    return $rows;
}

function ow_discovery(array $input): array {
    require_once __DIR__.'/patch.php';
    offerwatch_patch_guard();
    $id = wc_get_product_id_by_sku('UTC');
    $p = wc_get_product($id);
    if (!$p || $p->get_sku()!=='UTC' || $p->get_type()!=='simple') throw new RuntimeException('Missing fixture');
    $op = $input['op']??'';
    if ($op==='schedule') {
        // The broker, not the recipient, consumes this item-specific local timer.
        $alarms = [];
        add_action('woocommerce_after_product_object_save',static function ($saved) use (&$alarms,$id) {
            if ($saved->get_id()!==$id || !$saved->get_date_on_sale_from('edit')) return;
            $alarms[] = $saved->get_date_on_sale_from('edit')->getTimestamp();
        });
        $from=$input['first'];
        $to=$input['end'];
        if (!is_int($from) || !is_int($to) || $from<=time() || $from>time()+180 || $to<=$from || $to>$from+180 ||
            !in_array($input['price'],[99999,100000],true)) throw new RuntimeException('Bad schedule');
        $p->set_sale_price((string)$input['price']);
        $p->set_date_on_sale_from($from);
        $p->set_date_on_sale_to($to-1); // Woo view includes its last stored second.
        $p->save();
        if (array_unique($alarms)!==[$from]) throw new RuntimeException('Missing save event');
        return ['alarm'=>$alarms[0], 'end'=>$p->get_date_on_sale_to('edit')->getTimestamp()+1];
    }
    if ($op==='scheduled_terms') {
        // Only the public synthetic test SKU in this private CLI fixture.
        $from = $p->get_date_on_sale_from('edit');
        $to = $p->get_date_on_sale_to('edit');
        if (!$from || !$to || $p->get_sale_price('edit') !== '100000'
            || $p->get_status() !== 'publish' || !$p->is_visible() || post_password_required($id)) {
            throw new RuntimeException('No public lab schedule');
        }
        return ['sku'=>'UTC', 'first'=>$from->getTimestamp(), 'end'=>$to->getTimestamp()+1,
            'price'=>(int)$p->get_sale_price('edit')];
    }
    if ($op==='cancel') {
        $p->set_sale_price('');
        $p->set_date_on_sale_from(null);
        $p->set_date_on_sale_to(null);
        $p->save();
        $check = wc_get_product($id);
        if ($check->get_date_on_sale_from('edit') || $check->get_date_on_sale_to('edit')
            || $check->get_sale_price('edit')!=='') throw new RuntimeException('Sale still scheduled');
        return ['cancelled'=>true];
    }
    if ($op==='start' || $op==='end') {
        $hook = 'wc_product_'.$op.'_scheduled_sale';
        $events = [];
        add_action($hook,static function ($pid) use (&$events,$id) {
            if ($pid===$id) $events[]='UTC';
        },100);
        do_action($hook,$id);
        return $events;
    }
    if ($op==='due') {
        $from=$p->get_date_on_sale_from('edit');
        $to=$p->get_date_on_sale_to('edit');
        return $from && $to && $from->getTimestamp()===$input['alarm'] && time()>=$input['alarm']
            && time()<=$to->getTimestamp() && $p->get_status()==='publish' && $p->is_visible()
            && !post_password_required($id) && $p->is_in_stock() && $p->is_purchasable()
            && $p->is_on_sale() ? ['UTC'] : [];
    }
    if ($op==='snapshot') {
        $page=ow_page($id);
        $edited=$p->get_date_modified('edit');
        if (!$edited || !$page['stock'] || $page['sku']!=='UTC') throw new RuntimeException('Missing public price');
        $extra='<script type="application/ld+json">'.wp_json_encode($page['schema'],JSON_HEX_TAG).'</script>';
        return ['html'=>$page['html'],'markup'=>$page['html'].$extra,'modified'=>$edited->getTimestamp()];
    }
    if ($op==='html' || $op==='markup') {
        $page=ow_page($id);
        $extra=$op==='markup'?'<script type="application/ld+json">'.wp_json_encode($page['schema'],JSON_HEX_TAG).'</script>':'';
        return ['document'=>$page['html'].$extra];
    }
    if (in_array($op,['filter','list','flag','max'],true)) {
        $ids=['UTC'=>$id];
        foreach (['BASE','DEAL'] as $sku) $ids[$sku]=wc_get_product_id_by_sku($sku);
        return ow_one_search($ids,$op);
    }
    if ($op==='storage') return ['raw'=>(int)$p->get_price('edit'),'view'=>(int)$p->get_price()];
    throw new RuntimeException('Unknown discovery operation');
}

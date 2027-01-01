<?php
// Single SELECT on the disposable store socket. No WordPress initialization or writes.
if (PHP_SAPI!=='cli' || $role!=='trail_scan' || getcwd()!==getenv('OW_LAB') ||
    ABSPATH!==$dir.'/wordpress/' || DB_HOST!=="localhost:$dir/store.sock" ||
    !WP_HTTP_BLOCK_EXTERNAL || WP_ENVIRONMENT_TYPE!=='local') exit(1);
$a=OFFERWATCH_DELIVERY;
$ids=array_keys($a['items']);
if ($ids!==range(10,109) || $a['profile']!=='KR-single-no-extras-v1' || $a['until']<=time()) exit(1);
$approved=implode(',',$ids);
$t=hrtime(true);
mysqli_report(MYSQLI_REPORT_ERROR|MYSQLI_REPORT_STRICT);
$db=new mysqli('localhost',DB_USER,DB_PASSWORD,DB_NAME,0,$dir.'/store.sock');
$connected=hrtime(true);
// One consistent statement on this InnoDB fixture. Preserve duplicate metadata rows.
// No text concatenation limits, MAX(timestamp) shortcut, or customer/order tables.
$sql=<<<SQL
SELECT 'p' kind, ID item, 0 seq, 'post' field_name,
       BINARY JSON_ARRAY(post_type,post_status,post_name,post_password<>'') facts,
       post_modified_gmt stamp FROM ow_posts WHERE ID IN ($approved)
UNION ALL
SELECT 'm', post_id, meta_id, meta_key, BINARY meta_value, NULL
FROM ow_postmeta WHERE post_id IN ($approved) AND meta_key IN
('_regular_price','_price','_sale_price','_sale_price_dates_from','_sale_price_dates_to',
 '_sku','_stock','_stock_status','_manage_stock','_backorders','_tax_status','_virtual')
UNION ALL
SELECT 't', r.object_id, t.term_taxonomy_id, t.taxonomy, BINARY t.term_id, NULL
FROM ow_term_relationships r JOIN ow_term_taxonomy t ON t.term_taxonomy_id=r.term_taxonomy_id
WHERE r.object_id IN ($approved) AND t.taxonomy IN ('product_visibility','product_type','product_shipping_class')
UNION ALL
SELECT 'o', 0, option_id, option_name, BINARY option_value, NULL FROM ow_options
WHERE option_name IN ('woocommerce_shipping_hide_rates_when_free','woocommerce_ship_to_countries',
'woocommerce_specific_ship_to_countries','woocommerce_allowed_countries','woocommerce_specific_allowed_countries',
'woocommerce_exclude_countries','woocommerce_coming_soon','woocommerce_currency','woocommerce_price_num_decimals',
'woocommerce_manage_stock','woocommerce_hide_out_of_stock_items')
 OR option_name REGEXP '^woocommerce_(flat_rate|free_shipping)_[0-9]+_settings$'
UNION ALL
SELECT 'z', zone_id, 0, 'zone', BINARY zone_order, NULL FROM ow_woocommerce_shipping_zones
UNION ALL
SELECT 'l', zone_id, location_id, location_type, BINARY location_code, NULL FROM ow_woocommerce_shipping_zone_locations
UNION ALL
SELECT 's', zone_id, instance_id, method_id, BINARY JSON_ARRAY(method_order,is_enabled), NULL
FROM ow_woocommerce_shipping_zone_methods ORDER BY kind,item,field_name,seq
SQL;
$raw=$db->query($sql);
$finished=hrtime(true);
$facts=hash_init('sha256');
hash_update($facts,serialize($a));
$timestamps=$dates=[];
$bytes=0;
while ($r=$raw->fetch_row()) {
    [$kind,$id,$seq,$key,$value,$modified]=$r;
    $bytes+=array_sum(array_map(static fn($v)=>strlen((string)$v),$r));
    if ($kind==='p') $timestamps[$id]=$modified;
    if ($kind==='m' && in_array($key,['_sale_price_dates_from','_sale_price_dates_to'],true)) {
        $dates[$id][$key]=(int)$value;
    }
    hash_update($facts,serialize([$kind,$id,$key,$value]));
}
$now=time();
$phase=[];
foreach($dates as $id=>$d) {
    $from=$d['_sale_price_dates_from']??0;
    $to=$d['_sale_price_dates_to']??0;
    $phase[$id]=[
        $from && $now+90>=$from,$from && $now>=$from,
        $to && $now+62>$to,$to && $now>=$to,$to && $now>$to,
    ];
}
echo json_encode([
    'rows'=>$raw->num_rows,'payload'=>$bytes,'now'=>$now,
    'latest'=>max($timestamps),'stamps'=>hash('sha256',serialize($timestamps)),
    'state'=>hash_final($facts),'phase'=>hash('sha256',serialize($phase)),
    'connect_us'=>intdiv($connected-$t,1000),'select_us'=>intdiv($finished-$connected,1000),
    'digest_us'=>intdiv(hrtime(true)-$finished,1000)
],JSON_THROW_ON_ERROR);
exit(0);

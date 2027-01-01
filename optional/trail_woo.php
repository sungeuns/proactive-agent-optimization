<?php
// Isolated synthetic mutation controls, deliberately separate from the read-only sampler.
if (PHP_SAPI!=='cli' || $role!=='trail_change' || get_current_user_id() ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || wp_get_environment_type()!=='local') exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
if (array_keys(OFFERWATCH_DELIVERY['items'])!==range(10,109)) exit(1);
$p=wc_get_product(10);
if (!$p || !$p->is_type('simple')) exit(1);
$op=$input['op'];
function trail_write($table,$set,$where): void {
    global $wpdb;
    if ($wpdb->update($table,$set,$where)!==1) throw new RuntimeException('Expected one synthetic row');
}
function trail_meta($key,$value): void {
    global $wpdb;
    trail_write($wpdb->postmeta,['meta_value'=>$value],['post_id'=>10,'meta_key'=>$key]);
}
switch ($op) {
    case 'wc-price':
        $p->set_regular_price('97000');
        $p->save();
        break;
    case 'title':
        wp_update_post(['ID'=>10,'post_title'=>'Only a display title']);
        break;
    case 'same':
        $p->set_regular_price($p->get_regular_price('edit'));
        $p->save();
        break;
    case 'raw-price':
    case 'transient':
    case 'rollback':
        $v=$op==='transient'?'91000':'96500';
        foreach (['_price','_regular_price'] as $key) trail_meta($key,$v);
        break;
    case 'raw-stock':
    case 'raw-in':
        trail_meta('_stock_status',$op==='raw-in'?'instock':'outofstock');
        break;
    case 'raw-sku':
    case 'raw-sku-back':
        trail_meta('_sku',$op==='raw-sku'?'BOARD-ALT':'BOARD-001');
        break;
    case 'raw-private':
    case 'raw-publish':
        trail_write($wpdb->posts,['post_status'=>$op==='raw-private'?'private':'publish'],['ID'=>10]);
        break;
    case 'raw-rate':
        $key='woocommerce_flat_rate_'.get_option('ow_methods')['flat_rate'].'_settings';
        $options=get_option($key);
        $options['cost']='2500';
        trail_write($wpdb->options,['option_value'=>maybe_serialize($options)],['option_name'=>$key]);
        break;
    case 'raw-method':
    case 'raw-method-back':
        trail_write($wpdb->prefix.'woocommerce_shipping_zone_methods',
          ['is_enabled'=>$op==='raw-method'?0:1],['instance_id'=>get_option('ow_methods')['flat_rate']]);
        break;
    case 'irrelevant':
        update_post_meta(10,'_fixture_note','ignored');
        break;
    case 'batch':
        foreach (range(10,109) as $id) {
            $q=wc_get_product($id);
            $q->set_regular_price((string)(97000+$id));
            $q->save();
        }
        break;
    case 'scheduled':
        $start=time()+6;
        $end=$start+70;
        $p->set_sale_price('90000');
        $p->set_date_on_sale_from($start);
        $p->set_date_on_sale_to($end);
        $p->save();
        ow_reply(compact('start','end'));
    default:
        exit(1);
}
ow_reply(['ok'=>true]);

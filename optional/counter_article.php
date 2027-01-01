<?php
// Synthetic LEAD-B only, on the disposable CLI store.
if (PHP_SAPI!=='cli' || $role!=='counter_article' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type()!=='local' || get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
if (($input['id']??0)!==11 || wc_get_product(11)->get_sku()!=='LEAD-B') exit(1);
if (isset($input['copy'])) {
    $actor=get_user_by('login','lead-manager');
    if (!$actor) exit(1);
    wp_set_current_user($actor->ID);
    $raw=$input['copy'];
    if (!current_user_can('edit_products') || !is_string($raw) || strlen($raw)>60000 || str_contains($raw,'<')) exit(1);
    $p=wc_get_product(11);
    $p->set_description($raw);
    if ($p->save()!==11) exit(1);
    ow_reply(['saved'=>get_post_field('post_content',11,'raw')===$raw]);
}
if (!is_bool($input['front'])) exit(1);
define('OFFERWATCH_COUNTER_DESCRIPTION',$input['front']);
$role='counter_woo';
require __DIR__.'/counter_woo.php';

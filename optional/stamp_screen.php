<?php
// Only used by the transient CLI fixture. Ask for exactly one fresh item.
if(PHP_SAPI !== 'cli' || !defined('ABSPATH') || !isset($role,$input)
    || $role !== 'stamp_one' || !defined('WP_HTTP_BLOCK_EXTERNAL')
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()
    || $_COOKIE || wp_get_environment_type() !== 'local') exit(1);
offerwatch_patch_guard();
offerwatch_meter_store();
$approved = array_slice(sparse_ids(),34,8,true);
$sku = $input['sku'] ?? null;
offerwatch_meter_check(array_keys($input) === ['sku'] && is_string($sku) && isset($approved[$sku]));
ow_reply(patrol_cart([$sku=>$approved[$sku]], '63122'));

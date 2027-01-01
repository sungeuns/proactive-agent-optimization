<?php
// One explicitly approved synthetic product. Read through the guest view after save.
if (PHP_SAPI !== 'cli' || $role !== 'chime_read' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type() !== 'local' || WP_HOME !== 'http://offerwatch.invalid' ||
    OFFERWATCH_AGENDA !== [11] || !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_-]+$~D', $dir) ||
    ABSPATH !== "$dir/wordpress/" || getcwd() !== $dir ||
    DB_HOST !== "localhost:$dir/store.sock") exit(1);
$p=wc_get_product(11);
if (!\OfferWatch\Agenda\allowed($p) || $p->get_sku() !== 'LEAD-B') exit(1);
$hook=json_decode(file_get_contents("$dir/knock.json"),true,16,JSON_THROW_ON_ERROR);
if ($hook['sku'] !== 'LEAD-B' || $hook['updates'] !== 1) exit(1);
$hint=\OfferWatch\Agenda\hint($p);
if (!$hint && ($p->get_date_on_sale_from('edit') || $p->get_date_on_sale_to('edit') ||
    $p->get_sale_price('edit') !== '')) exit(1);
ow_reply($hook+['check'=>$hint['check_at']??null]);

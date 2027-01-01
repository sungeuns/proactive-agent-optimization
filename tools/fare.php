<?php
// Only a trusted seller may run this read in the same approved local store.
if (PHP_SAPI !== 'cli' || !defined('WP_CLI') || !WP_CLI || !defined('ABSPATH')) exit(1);
try {
    if (!isset($args) || $args !== ['shipping']) throw new RuntimeException('Expected shipping');
    // Hide WP-CLI's arguments from the full catalog reader.
    (static function () {
        require_once __DIR__.'/meter.php';
    })();
    echo wp_json_encode(offerwatch_meter_rules(), JSON_THROW_ON_ERROR), "\n";
} catch (Throwable $error) {
    WP_CLI::error('Review the approved IDs, products and Korean guest shipping settings.');
}

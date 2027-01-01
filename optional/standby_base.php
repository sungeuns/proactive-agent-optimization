<?php
// Lab only. The parent has no WordPress, no database connection and no cart.
$root = getenv('OW_LAB');
$boot = $argv[1] ?? '';
if (PHP_SAPI !== 'cli' || !$root || $root !== getcwd() ||
    !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_-]+$~D', $root) ||
    !preg_match('~/ow-voucher-[a-zA-Z0-9_-]+/standby-[a-zA-Z0-9_-]+\.php$~D', $boot) ||
    realpath($boot) !== $boot || !function_exists('pcntl_fork') ||
    !function_exists('opcache_get_status')) exit(1);

while (($line = fgets(STDIN, 32)) !== false) {
    if (defined('ABSPATH') || function_exists('WC') || class_exists('wpdb', false) ||
        !preg_match('/^(versions|X3[4-9]|X4[01])\n$/D', $line)) exit(1);
    $pid = pcntl_fork();
    if ($pid === 0) {
        $sku = trim($line);
        $argv[1] = $sku === 'versions' ? 'versions' : 'stamp_one';
        $owInput = $sku === 'versions' ? '{}' : json_encode(['sku' => $sku], JSON_THROW_ON_ERROR);
        require $boot;
        exit(1);
    }
    if ($pid < 0 || pcntl_waitpid($pid, $status) !== $pid ||
        !pcntl_wifexited($status) || pcntl_wexitstatus($status) !== 0) exit(1);
    $state = opcache_get_status(false);
    if (!$state || !$state['opcache_enabled']) exit(1);
    fwrite(STDOUT, json_encode([
        'scripts' => $state['opcache_statistics']['num_cached_scripts'],
        'hits' => $state['opcache_statistics']['hits'],
        'used' => $state['memory_usage']['used_memory'],
        'full' => $state['cache_full'],
    ], JSON_THROW_ON_ERROR) . "\n");
}

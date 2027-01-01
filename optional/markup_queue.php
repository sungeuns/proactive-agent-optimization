<?php
// Disposable CLI lab. Every call boots WordPress in a new child process.
// The four independent parents only keep compiled PHP code, never cart state.
$root = getenv('OW_LAB');
if (PHP_SAPI !== 'cli' || !$root || $root !== getcwd() || realpath($root) !== $root ||
    !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_-]+$~D', $root) ||
    !function_exists('pcntl_fork') || !function_exists('opcache_get_status') ||
    !is_file('wordpress/wp-settings.php') || is_file('wordpress/wp-config.php') ||
    realpath('markup-queue-boot.php') !== $root.'/markup-queue-boot.php') exit(1);

while (($line = fgets(STDIN, 16)) !== false) {
    if (defined('ABSPATH') || function_exists('WC') || class_exists('wpdb', false) ||
        !in_array($line, ["versions\n", "cart\n"], true)) exit(1);
    $pid = pcntl_fork();
    if ($pid === 0) {
        $argv[1] = $line === "versions\n" ? 'versions' : 'lead_woo';
        $owInput = $argv[1] === 'versions' ? '{}' : '{"op":"cart","id":11}';
        require $root.'/markup-queue-boot.php';
        exit(1);
    }
    if ($pid < 0 || pcntl_waitpid($pid, $status) !== $pid ||
        !pcntl_wifexited($status) || pcntl_wexitstatus($status) !== 0) exit(1);
    $state = opcache_get_status(false);
    if (!$state || !$state['opcache_enabled'] || $state['cache_full'] ||
        !$state['opcache_statistics']['num_cached_scripts']) exit(1);
    $reply = json_encode(['hits'=>$state['opcache_statistics']['hits']], JSON_THROW_ON_ERROR)."\n";
    if (fwrite(STDOUT, $reply) !== strlen($reply) || !fflush(STDOUT)) exit(1);
}

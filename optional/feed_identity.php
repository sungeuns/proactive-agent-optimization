<?php
// Bundled parser only. No WordPress installation, URL fetch, user profile or mail.
if (PHP_SAPI !== 'cli' || ini_get('allow_url_fopen')) exit(1);
require 'wordpress/wp-includes/SimplePie/autoloader.php';
$observations = [];
foreach(json_decode(stream_get_contents(STDIN), true, 8, JSON_THROW_ON_ERROR) as $xml) {
    $feed = new SimplePie\SimplePie();
    $feed->enable_cache(false);
    $feed->set_raw_data($xml);
    if (!$feed->init()) throw new RuntimeException('Parse failed');
    $rows = [];
    foreach ($feed->get_items() as $row) {
        $rows[] = [$row->get_id(), $row->get_id(true), $row->get_permalink(),
            $row->get_title(), $row->get_content()];
    }
    $observations[] = $rows;
}
echo json_encode([SimplePie\SimplePie::VERSION, $observations], JSON_THROW_ON_ERROR);

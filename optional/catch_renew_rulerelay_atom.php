<?php
// Synthetic documents on stdin only. No WP bootstrap, HTTP client or cache.
if (PHP_SAPI !== 'cli' || PHP_VERSION !== '8.5.4' || ini_get('allow_url_fopen') ||
    $argc !== 2 || extension_loaded('curl')) {
    exit(1);
}
require $argv[1];
$docs = json_decode(stream_get_contents(STDIN), true, 8, JSON_THROW_ON_ERROR);
if (count($docs) !== 8) exit(2);
$results = [];
foreach ($docs as $xml) {
    $feed = new SimplePie\SimplePie();
    $feed->enable_cache(false);
    $feed->set_raw_data($xml);
    if (!$feed->init()) throw new RuntimeException('Parse failed');
    $items = [];
    foreach ($feed->get_items() as $item) {
        $id = basename($item->get_id());
        if (isset($items[$id])) throw new RuntimeException('Duplicate item');
        $items[$id] = json_decode(html_entity_decode($item->get_content()), true, 8, JSON_THROW_ON_ERROR);
    }
    $removed = [];
    foreach ($feed->get_feed_tags('http://purl.org/atompub/tombstones/1.0', 'deleted-entry') ?? [] as $t) {
        $removed[] = basename($t['attribs']['']['ref']);
    }
    $results[] = [
        'complete' => count($feed->get_feed_tags('http://purl.org/syndication/history/1.0', 'complete') ?? []),
        'items' => (object)$items,
        'removed' => $removed,
    ];
}
echo json_encode(['php' => PHP_VERSION, 'simplepie' => SimplePie\SimplePie::VERSION,
    'documents' => $results], JSON_THROW_ON_ERROR);

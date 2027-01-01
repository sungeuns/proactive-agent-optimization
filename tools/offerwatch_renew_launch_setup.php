<?php
// Loaded after Bulletin v0.2.0 by the Launchpad pilot. No remote writes or customer records.
defined('ABSPATH') || exit;

final class OfferWatch_Launchpad {
    private const OPTION = 'offerwatch_launchpad_selection';
    private const ACTION = 'offerwatch_launch_save';
    private const PAGE = 'offerwatch-launchpad';
    private static bool $external;

    public static function boot(): void {
        self::$external = defined('OFFERWATCH_BULLETIN_IDS');
        // On a settings write only, validate the proposed list through the actual
        // Bulletin reader before replacing the persistent selection. Constants last
        // just for this request. All other requests use the last committed selection.
        if (!self::$external && !(is_admin() && ($_SERVER['REQUEST_METHOD'] ?? '') === 'POST'
            && ($GLOBALS['pagenow'] ?? '') === 'admin-post.php'
            && ($_POST['action'] ?? '') === self::ACTION)) {
            define('OFFERWATCH_BULLETIN_IDS', self::selection()['ids']);
        }
        add_action('admin_menu', static function () {
            if (self::manager()) {
                add_submenu_page('woocommerce', 'OfferWatch Launchpad', 'OfferWatch Launchpad',
                    'manage_woocommerce', self::PAGE, [self::class, 'page']);
            }
        }, 99);
        add_action('admin_post_' . self::ACTION, [self::class, 'save']);
        add_action('woocommerce_single_product_summary', [self::class, 'product'], 35);
        // Block themes may omit the classic single-product summary action.
        add_action('wp_footer', [self::class, 'product'], 5);
    }

    private static function manager(): bool {
        return current_user_can('manage_woocommerce') && current_user_can('publish_products');
    }

    private static function valid($ids): bool {
        if (!is_array($ids) || !array_is_list($ids) || count($ids) > 1000) {
            return false;
        }
        $seen = [];
        foreach ($ids as $id) {
            if (!is_int($id) || $id < 1 || $id > 2147483647 || isset($seen[$id])) {
                return false;
            }
            $seen[$id] = true;
        }
        return true;
    }

    private static function selection(): array {
        $data = get_option(self::OPTION, []);
        if (is_array($data) && self::valid($data['ids'] ?? null) && is_string($data['revision'] ?? null)
            && wp_is_uuid($data['revision'], 4)) {
            return $data;
        }
        return ['ids' => [], 'revision' => 'initial'];
    }

    private static function ids(): array {
        $ids = defined('OFFERWATCH_BULLETIN_IDS') ? OFFERWATCH_BULLETIN_IDS : [];
        return self::valid($ids) ? $ids : [];
    }

    private static function catalog(): array {
        $response = OfferWatch_Renew_Bulletin::read(true)->get_data();
        return array_column($response['items'], null, 0);
    }

    private static function parse($input): ?array {
        if (!is_string($input) || strlen($input) > 16000) {
            return null;
        }
        $input = trim(wp_unslash($input), " \t\r\n");
        $parts = preg_split('/(?:[ \t\r\n]*,[ \t\r\n]*|[ \t\r\n]+)/', $input);
        if (!$parts || count($parts) > 1000) {
            return null;
        }
        $ids = [];
        foreach ($parts as $p) {
            if (!preg_match('/^[1-9][0-9]{0,9}$/D', $p) || (int) $p > 2147483647) {
                return null;
            }
            $ids[] = (int) $p;
        }
        sort($ids, SORT_NUMERIC);
        return self::valid($ids) ? $ids : null;
    }

    private static function nonce_action(): string {
        return self::ACTION . '_' . self::selection()['revision'];
    }

    public static function apply(): string {
        if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST' || ($_POST['action'] ?? '') !== self::ACTION
            || !self::manager() || self::$external || defined('OFFERWATCH_BULLETIN_IDS') || is_multisite()) {
            return 'forbidden';
        }
        $nonce = $_POST['_wpnonce'] ?? null;
        if (!is_string($nonce) || !wp_verify_nonce($nonce, self::nonce_action())) {
            return 'stale';
        }
        $mode = $_POST['operation'] ?? '';
        $ids = [];
        if ($mode === 'save') {
            if (($_POST['consent'] ?? '') !== 'publish') {
                return 'consent';
            }
            $ids = self::parse($_POST['ids'] ?? null);
            if ($ids === null) {
                return 'invalid';
            }
            foreach ($ids as $id) {
                if (!current_user_can('edit_post', $id)) {
                    return 'invalid';
                }
            }
            define('OFFERWATCH_BULLETIN_IDS', $ids);
            if (array_keys(self::catalog()) !== $ids) {
                return 'unsupported';
            }
        } elseif ($mode !== 'clear') {
            return 'invalid';
        }
        // A revision also prevents an old form from re-enabling publication
        // after the administrator cleared it and returned to an empty list.
        $value = ['ids' => $ids, 'revision' => wp_generate_uuid4()];
        if (!update_option(self::OPTION, $value, false) || self::selection() !== $value) {
            return 'storage';
        }
        return $mode === 'clear' ? 'cleared' : 'saved';
    }

    public static function save(): void {
        $status = self::apply();
        if ($status === 'forbidden') {
            wp_die('이 설정을 변경할 권한이 없습니다.', '', ['response' => 403]);
        }
        wp_safe_redirect(add_query_arg(['page' => self::PAGE, 'ow' => $status],
            admin_url('admin.php')), 303);
        exit;
    }

    private static function origin(): string {
        $url = untrailingslashit((string) get_option('home'));
        if (strlen($url) > 261 || !preg_match('~^https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$~D', $url)) {
            return '';
        }
        return $url;
    }

    private static function copy_field(int $id, string $sku): void {
        $origin = self::origin();
        if ($origin === '') {
            return;
        }
        $url = $origin . '/wp-json/offerwatch/v1/catalog#offerwatch=' . $id . '.' . $sku;
        $field = 'offerwatch-link-' . $id;
        echo '<label for="' . esc_attr($field) . '">비서용 링크 복사 · ' . esc_html($sku) . '</label>';
        echo '<input id="' . esc_attr($field) . '" class="offerwatch-link" type="text" readonly'
            . ' value="' . esc_attr($url) . '" style="width:100%" dir="ltr">';
    }

    public static function product(): void {
        static $shown = false;
        if ($shown || !function_exists('is_product') || !is_product() || !self::origin()) {
            return;
        }
        $id = get_queried_object_id();
        if ($id <= 0 || !in_array($id, self::ids(), true)
            || (doing_action('woocommerce_single_product_summary') && $id !== get_the_ID())) {
            return;
        }
        $item = self::catalog()[$id] ?? null;
        if ($item === null) {
            return;
        }
        $shown = true;
        echo '<div class="offerwatch-product">';
        self::copy_field($id, $item[1]);
        echo '<p>이 주소를 복사해 개인 비서에서 가격 한도와 기한을 직접 설정하세요. 복사만으로 알림에 등록되지 않습니다.</p></div>';
    }

    public static function page(): void {
        if (!self::manager()) {
            wp_die('접근할 권한이 없습니다.', '', ['response' => 403]);
        }
        $ids = self::ids();
        $items = self::catalog();
        $messages = [
            'saved' => '공개할 상품을 저장했습니다.',
            'cleared' => '상품 공개를 모두 해제했습니다.',
            'stale' => '설정이 바뀌었거나 시간이 지났습니다. 현재 목록을 확인하고 다시 저장하세요.',
            'invalid' => '전체 목록을 유지했습니다. 권한이 있는 상품의 숫자 ID를 중복 없이 입력하세요.',
            'consent' => '공개 동의가 필요합니다. 이전 목록을 유지했습니다.',
            'unsupported' => '이전 목록을 유지했습니다. 상품 공개 상태, SKU, 가격과 배송 조건을 확인하세요.',
            'storage' => '저장을 확인할 수 없습니다. 현재 공개 목록을 확인하세요.',
        ];
        $status = $_GET['ow'] ?? '';
        echo '<div class="wrap"><h1>OfferWatch Launchpad</h1>';
        if (is_string($status) && isset($messages[$status])) {
            $class = in_array($status, ['saved', 'cleared'], true) ? 'notice-success' : 'notice-error';
            echo '<div id="offerwatch-notice" class="notice ' . $class . '"><p>' . esc_html($messages[$status]) . '</p></div>';
        }
        echo '<p id="offerwatch-status">선택한 상품 ' . count($ids) . '개 · 현재 목록에 포함된 상품 ' . count($items) . '개</p>';
        echo '<p>선택한 상품의 ID, SKU, 정상가, 현재 가격, 배송비, 재고 여부, 진행 중인 할인 기간과 다음 행사 시작 시각을 누구나 볼 수 있습니다. 상품을 수정해도 해당 ID의 공개 설정은 유지됩니다.</p>';
        echo '<p>매장은 관심 목록이나 예산을 수집하지 않습니다. 공개를 해제하면 이후 목록에서 빠지지만 이미 전달하거나 캐시한 정보는 회수되지 않습니다.</p>';
        if (self::$external || is_multisite()) {
            echo '<p>읽기 전용입니다. OFFERWATCH_BULLETIN_IDS가 설정된 경우 해당 설정에서 공개 범위를 바꾸세요. 멀티사이트는 지원하지 않습니다.</p>';
        } else {
            echo '<form method="post" action="' . esc_url(admin_url('admin-post.php')) . '">';
            wp_nonce_field(self::nonce_action());
            echo '<input type="hidden" name="action" value="' . self::ACTION . '">';
            echo '<p><label for="offerwatch-ids"><strong>공개할 상품 ID 전체 목록</strong></label></p>';
            echo '<textarea id="offerwatch-ids" name="ids" rows="3" cols="55" maxlength="16000" aria-describedby="offerwatch-help">'
                . esc_textarea(implode(', ', $ids)) . '</textarea>';
            echo '<p id="offerwatch-help">상품 메뉴에서 ID를 확인하고 쉼표나 줄바꿈으로 구분해 1~1,000개를 입력하세요. 목록을 저장하면 기존 선택을 대체합니다. 일부라도 부적격이면 모두 거부합니다.</p>';
            echo '<p>공개된 단순 상품과 목록 내 고유 SKU, 소수점 없는 원화, 세금과 쿠폰 미사용이 필요합니다. 실물은 한국 전체 한 구역의 정액 배송, 가상 상품은 무료 배송만 지원합니다.</p>';
            echo '<p><label><input type="checkbox" id="offerwatch-consent" name="consent" value="publish"> 선택한 상품의 정보 공개에 동의합니다.</label></p>';
            echo '<button id="offerwatch-save" type="submit" name="operation" value="save" class="button button-primary">공개 목록 저장</button> ';
            echo '<button id="offerwatch-clear" type="submit" name="operation" value="clear" class="button">공개 전부 해제</button></form>';
        }
        if (!self::origin()) {
            echo '<p>비서용 링크를 표시하려면 HTTPS 도메인 루트에 사이트 주소를 설정하세요.</p>';
        } elseif ($items) {
            $base = self::origin() . '/wp-json/offerwatch/v1/';
            echo '<p><a href="' . esc_url($base . 'catalog') . '">전체 공개 목록</a> · <a href="'
                . esc_url($base . 'bulletin') . '">진행 중인 할인</a></p>';
            echo '<h2>비서용 링크</h2><p>로그아웃한 창에서 공개 목록과 상품의 실제 금액을 확인하세요. 비서에는 매장 주소와 상품 식별자만 전달됩니다.</p>';
            foreach ($items as $id => $item) {
                echo '<p>';
                self::copy_field($id, $item[1]);
                echo '</p>';
            }
        }
        echo '</div>';
    }
}

OfferWatch_Launchpad::boot();

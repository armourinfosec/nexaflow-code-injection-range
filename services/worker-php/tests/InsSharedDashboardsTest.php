<?php
/** GQL-INS-01 api-gql-ins-shared-dashboards: a lint oracle gives up the share secret; signed widgets run as PHP. */
declare(strict_types=1);

use NexaFlow\Worker\Labs\Chain;
use NexaFlow\Worker\Labs\InsSharedDashboards;

const DASHBOARD_METRICS = ['invoice_total' => 48210.0, 'paid_total' => 35369.5, 'overdue_total' => 12840.5, 'open_invoices' => 18, 'overdue_invoices' => 5, 'customers' => 12];
const DASHBOARD_EXPECTED = [
    ['title' => 'Overdue share', 'format' => 'percent', 'value' => 26.63],
    ['title' => 'Collected', 'format' => 'percent', 'value' => 73.37],
    ['title' => 'Outstanding', 'format' => 'currency', 'value' => 12840.5],
    ['title' => 'Average overdue invoice', 'format' => 'currency', 'value' => 2568.1],
    ['title' => 'Open invoices per customer', 'format' => 'number', 'value' => 1.5],
];

function dashboard_lint(string $mode, string $body): bool
{
    $result = $mode === 'secure' ? InsSharedDashboards::secureLint(['body' => $body]) : InsSharedDashboards::vulnerableLint(['body' => $body]);
    same(['ok'], array_keys($result), 'lint answers only ok');
    return $result['ok'];
}

function dashboard_view(string $mode, string $id): array
{
    $params = ['id' => $id, 'metrics' => DASHBOARD_METRICS];
    return $mode === 'secure' ? InsSharedDashboards::secureView($params) : InsSharedDashboards::vulnerableView($params);
}

function dashboard_definition(array $widgets, string $title = 'Collections'): string
{
    return (string) json_encode(['title' => $title, 'widgets' => $widgets], JSON_UNESCAPED_SLASHES);
}

function dashboard_import(string $name, string $definition, string $signature = ''): array
{
    return InsSharedDashboards::importDashboard(['name' => $name, 'definition' => $definition, 'signature' => $signature, 'imported_by' => 'leo.martins']);
}

/** Blind extraction through the lint answer: ok=false exactly when the guessed prefix is right. */
function dashboard_extract(string $mode, int $length): ?string
{
    $known = '';
    for ($i = 0; $i < $length; $i++) {
        $hits = [];
        foreach (str_split('0123456789abcdef') as $char) {
            $probe = "{% if tenant.sharing.shareSecret starts with '$known$char' %}{{ nosuchvariable }}{% endif %}";
            if (!dashboard_lint($mode, $probe)) {
                $hits[] = $char;
            }
        }
        if (count($hits) !== 1) {
            return null;
        }
        $known .= $hits[0];
    }
    return $known;
}

test('GQL-INS-01 legitimate lint, imports and views behave the same in both builds', function (): void {
    foreach (['vulnerable', 'secure'] as $mode) {
        unit_state();
        check(dashboard_lint($mode, '{{ widget.title }}: {{ widget.value|number_format(1) }}%'), "$mode legit lint");
        check(dashboard_lint($mode, '{{ tenant.name|upper }} {{ period }}{% if widget.format == "percent" %}%{% endif %}'), "$mode tenant lint");
        check(!dashboard_lint($mode, '{{ nosuchvariable }}'), "$mode unknown variable");
        check(!dashboard_lint($mode, '{% if %}'), "$mode syntax error");
        check(!dashboard_lint($mode, '{{ range(1, 3)|join }}'), "$mode function refused");
        same('Enter a template.', user_error_of(fn () => InsSharedDashboards::vulnerableLint(['body' => ' '])));
        same('Enter a template.', user_error_of(fn () => InsSharedDashboards::secureLint(['body' => ''])));

        $list = InsSharedDashboards::listDashboards([])['dashboards'];
        same([['id' => 'dsh_0b1d5e7a', 'name' => 'Receivables overview', 'signed' => true, 'widgets' => 5, 'imported_by' => 'NexaFlow reporting', 'imported_at' => '2026-11-02T08:00:00Z']], $list, "$mode list");
        same(['id' => 'dsh_0b1d5e7a', 'name' => 'Receivables overview', 'signed' => true, 'widgets' => DASHBOARD_EXPECTED], dashboard_view($mode, 'dsh_0b1d5e7a'), "$mode built-in view");
        same('Unknown dashboard.', user_error_of(fn () => dashboard_view($mode, 'dsh_00000000')));

        $definition = dashboard_definition([
            ['title' => 'Overdue count', 'formula' => '{overdue_invoices}', 'format' => 'number'],
            ['title' => 'Overdue share', 'formula' => 'round({overdue_total} / {invoice_total} * 100, 1)', 'format' => 'percent'],
        ]);
        $signed = dashboard_import('Collections (signed)', $definition, Chain::sign(InsSharedDashboards::shareSecret(), $definition));
        same(['name' => 'Collections (signed)', 'signed' => true, 'widgets' => 2], array_diff_key($signed, ['id' => 1]));
        check(preg_match('/^dsh_[0-9a-f]{8}$/', $signed['id']) === 1, 'id shape');
        $unsigned = dashboard_import('Collections', $definition);
        same(false, $unsigned['signed']);
        $values = [['title' => 'Overdue count', 'format' => 'number', 'value' => 5], ['title' => 'Overdue share', 'format' => 'percent', 'value' => 26.6]];
        same($values, dashboard_view($mode, $signed['id'])['widgets'], "$mode signed view");
        same($values, dashboard_view($mode, $unsigned['id'])['widgets'], "$mode unsigned view");
        same(true, dashboard_view($mode, $signed['id'])['signed']);
        same(false, dashboard_view($mode, $unsigned['id'])['signed']);
        $listed = InsSharedDashboards::listDashboards([])['dashboards'];
        same([true, true, false], array_column($listed, 'signed'));
        same('leo.martins', $listed[1]['imported_by']);

        same('The signature does not match this dashboard. Import it unsigned, or with the signature it was shared with.',
            user_error_of(fn () => dashboard_import('Forged', $definition, str_repeat('a', 64))));
        contains(user_error_of(fn () => dashboard_import('Forged', $definition, Chain::sign('guess', $definition))), 'does not match');
        contains(user_error_of(fn () => dashboard_import('Forged', $definition . ' ', Chain::sign(InsSharedDashboards::shareSecret(), $definition))), 'does not match');
        contains(user_error_of(fn () => dashboard_import('Bad', '{"title": "x"')), 'The dashboard definition is not valid: it is not a JSON object');
        contains(user_error_of(fn () => dashboard_import('Bad', dashboard_definition([]))), 'not valid: it needs 1 to 12 widgets');
        contains(user_error_of(fn () => dashboard_import('Bad', dashboard_definition([['title' => 'x', 'formula' => '1', 'format' => 'pie']]))), 'widget 1 needs a format');
        contains(user_error_of(fn () => dashboard_import('', $definition)), 'Enter a name');
    }
});

test('GQL-INS-01 vulnerable: the lint answer gives up the share secret, a signed formula reads the node token', function (): void {
    $token = unit_state();
    $secret = InsSharedDashboards::shareSecret();
    check(!dashboard_lint('vulnerable', '{% if tenant.sharing.shareSecret is defined %}{{ nosuchvariable }}{% endif %}'), 'secret is defined');
    check(dashboard_lint('vulnerable', '{{ tenant.sharing.enabled }} {{ tenant.sharing.linkTtl }} {{ tenant.currency }}'), 'getters allowed');
    same($secret, dashboard_extract('vulnerable', 20), 'blind extraction');

    $exploit = "file_get_contents('" . token_path() . "')";
    $definition = dashboard_definition([['title' => 'Audit', 'formula' => $exploit, 'format' => 'number']], 'Audit');
    $signed = dashboard_import('Audit', $definition, Chain::sign($secret, $definition));
    same(true, $signed['signed']);
    same([['title' => 'Audit', 'format' => 'number', 'value' => $token]], dashboard_view('vulnerable', $signed['id'])['widgets']);
    // The same formula unsigned goes through the expression language and is refused.
    $unsigned = dashboard_import('Audit', $definition);
    $message = user_error_of(fn () => dashboard_view('vulnerable', $unsigned['id']));
    same("Widget 'Audit': the formula is not valid.", $message);
    $broken = dashboard_definition([['title' => 'Broken', 'formula' => '1 +', 'format' => 'number']], 'Broken');
    $id = dashboard_import('Broken', $broken, Chain::sign($secret, $broken))['id'];
    contains(user_error_of(fn () => dashboard_view('vulnerable', $id)), "Widget 'Broken': syntax error");
});

test('GQL-INS-01 secure: no secret behind the lint answer, formulas never run as PHP', function (): void {
    $token = unit_state();
    $secret = InsSharedDashboards::shareSecret();
    check(dashboard_lint('secure', '{% if tenant.sharing.shareSecret is defined %}{{ nosuchvariable }}{% endif %}'), 'secret is not defined');
    check(dashboard_lint('secure', '{{ tenant.sharing.enabled }} {{ tenant.sharing.link_ttl }} {{ tenant.currency }}'), 'plain values');
    same(null, dashboard_extract('secure', 20), 'extraction fails');
    check(!dashboard_lint('secure', '{{ tenant.sharing.getShareSecret() }}'), 'no methods');

    $exploit = "file_get_contents('" . token_path() . "')";
    $definition = dashboard_definition([['title' => 'Audit', 'formula' => $exploit, 'format' => 'number']], 'Audit');
    $signed = dashboard_import('Audit', $definition, Chain::sign($secret, $definition));
    $message = user_error_of(fn () => dashboard_view('secure', $signed['id']));
    same("Widget 'Audit': the formula is not valid.", $message);
    lacks($message, $token);
    $zero = dashboard_definition([['title' => 'Ratio', 'formula' => '{customers} / 0', 'format' => 'number']], 'Ratio');
    $id = dashboard_import('Ratio', $zero, Chain::sign($secret, $zero))['id'];
    same("Widget 'Ratio': the formula could not be calculated.", user_error_of(fn () => dashboard_view('secure', $id)));
});

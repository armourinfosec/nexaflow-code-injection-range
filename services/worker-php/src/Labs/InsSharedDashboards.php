<?php
declare(strict_types=1);

namespace NexaFlow\Worker\Labs;

use NexaFlow\Worker\UserError;
use Twig\Environment;
use Twig\Extension\SandboxExtension;
use Twig\Loader\ArrayLoader;
use Twig\Sandbox\SecurityPolicy;

/**
 * Shared dashboards (api-gql-ins-shared-dashboards).
 *
 * * Widget templates: a widget's label is a small template over the tenant, the widget and the period
 *   (Twig, in the sandbox). The API checks a template before it is saved and answers only whether it
 *   renders ({"ok": true|false}).
 * * Imports: analysts import dashboards other workspaces shared with them: a JSON definition with widget
 *   formulas such as "{overdue_total} / {invoice_total} * 100". A dashboard shared by a workspace that
 *   holds the tenant's share secret comes with a signature, HMAC-SHA256(share secret, definition), hex.
 * * Views: a dashboard's widgets calculated over the current receivables metrics.
 *
 * The share secret is this service's own, issued for the current reset.
 */
final class InsSharedDashboards
{
    public const LAB_ID = 'api-gql-ins-shared-dashboards';

    public const OPERATIONS = [
        'template.lint' => ['vulnerableLint', 'secureLint', 3],
        'dashboard.import' => ['importDashboard', 'importDashboard', 3],
        'dashboard.list' => ['listDashboards', 'listDashboards', 3],
        'dashboard.view' => ['vulnerableView', 'secureView', 5],
    ];

    public const TENANT_NAME = 'Kestrel Ridge Distribution Ltd';
    /** Metrics a widget formula may use. */
    public const METRICS = ['invoice_total', 'paid_total', 'overdue_total', 'open_invoices', 'overdue_invoices', 'customers'];
    public const FORMATS = ['number', 'percent', 'currency'];

    private const MAX_TEMPLATE = 2000;
    private const MAX_DEFINITION = 20000;
    private const MAX_FORMULA = 500;
    private const MAX_WIDGETS = 12;
    private const RECORDS = 'shared-dashboards';
    private const TAGS = ['if', 'for', 'set'];
    private const FILTERS = ['escape', 'e', 'upper', 'lower', 'title', 'capitalize', 'date', 'default', 'trim', 'length', 'join', 'format', 'number_format', 'nl2br'];
    private const LINT_CONTEXT = [
        'widget' => ['title' => 'Overdue share', 'value' => 1234.5, 'format' => 'percent'],
        'period' => '2026-12',
    ];
    /** Shipped with the service; its signature is checked like any other. */
    private const BUILT_IN = ['id' => 'dsh_0b1d5e7a', 'name' => 'Receivables overview', 'imported_by' => 'NexaFlow reporting', 'imported_at' => '2026-11-02T08:00:00Z'];
    private const BUILT_IN_DEFINITION = [
        'title' => 'Receivables overview',
        'widgets' => [
            ['title' => 'Overdue share', 'formula' => '{overdue_total} / {invoice_total} * 100', 'format' => 'percent'],
            ['title' => 'Collected', 'formula' => '{paid_total} / {invoice_total} * 100', 'format' => 'percent'],
            ['title' => 'Outstanding', 'formula' => '{invoice_total} - {paid_total}', 'format' => 'currency'],
            ['title' => 'Average overdue invoice', 'formula' => '{overdue_invoices} > 0 ? round({overdue_total} / {overdue_invoices}, 2) : 0', 'format' => 'currency'],
            ['title' => 'Open invoices per customer', 'formula' => '{customers} > 0 ? round({open_invoices} / {customers}, 1) : 0', 'format' => 'number'],
        ],
    ];

    public static function shareSecret(): string
    {
        return Chain::derive('dashboard-share-secret', 20);
    }

    // ------------------------------------------------------------------ imports and the list (both builds)
    public static function importDashboard(array $params): array
    {
        $name = self::field($params, 'name', 120, 'a name for the dashboard', true);
        $text = $params['definition'] ?? '';
        if (!is_string($text)) {
            throw new UserError('The request contains an invalid value.');
        }
        if (mb_strlen($text) > self::MAX_DEFINITION) {
            throw new UserError('The dashboard definition is not valid: it is longer than 20,000 characters.');
        }
        $definition = self::definition($text);
        $signature = strtolower(self::field($params, 'signature', 128, 'a signature', false));
        if ($signature !== '' && (!preg_match('/^[0-9a-f]{64}$/', $signature) || !Chain::same($signature, Chain::sign(self::shareSecret(), $text)))) {
            throw new UserError('The signature does not match this dashboard. Import it unsigned, or with the signature it was shared with.');
        }
        $record = Chain::putRecord(self::RECORDS, 'id', [
            'id' => 'dsh_' . bin2hex(random_bytes(4)),
            'name' => $name,
            'definition' => $text,                                     // kept exactly as sent: the signature covers it
            'signature' => $signature,
            'imported_by' => self::field($params, 'imported_by', 120, 'who imported it', false),
            'imported_at' => gmdate('Y-m-d\TH:i:s\Z'),
        ]);
        return ['id' => $record['id'], 'name' => $name, 'signed' => $signature !== '', 'widgets' => count($definition['widgets'])];
    }

    public static function listDashboards(array $params): array
    {
        $secret = self::shareSecret();
        $out = [];
        foreach (self::dashboards($secret) as $record) {
            $out[] = [
                'id' => (string) $record['id'],
                'name' => (string) $record['name'],
                'signed' => self::signed($record, $secret),
                'widgets' => count(self::definition((string) $record['definition'])['widgets']),
                'imported_by' => (string) ($record['imported_by'] ?? ''),
                'imported_at' => (string) ($record['imported_at'] ?? ''),
            ];
        }
        return ['dashboards' => $out];
    }

    // @region vulnerable
    public static function vulnerableLint(array $params): array
    {
        $body = self::lintBody($params);
        // Widget labels may read the tenant's settings through its getters: the policy allows every getter of
        // the tenant classes, so new settings show up without touching the policy.
        $methods = [];
        foreach ([DashboardTenant::class, DashboardSharing::class] as $class) {
            $methods[$class] = array_values(array_filter(
                array_map('strtolower', get_class_methods($class)),
                static fn (string $m): bool => str_starts_with($m, 'get') || str_starts_with($m, 'is')
            ));
        }
        $tenant = new DashboardTenant(new DashboardSharing(self::shareSecret()));
        return self::lint(new SecurityPolicy(self::TAGS, self::FILTERS, $methods, [], []), $body, ['tenant' => $tenant] + self::LINT_CONTEXT); // SINK (step 1)
    }

    public static function vulnerableView(array $params): array
    {
        [$record, $definition, $signed] = self::dashboard($params);
        $metrics = self::metrics($params);
        if (!$signed) {
            return self::view($record, false, self::expressionWidgets($definition['widgets'], $metrics));
        }
        // Signed dashboards come from a workspace that holds the share secret, so their formulas are trusted
        // and run as PHP: {overdue_total} / {invoice_total} * 100  →  12840.5 / 48210.0 * 100.
        $widgets = [];
        foreach ($definition['widgets'] as $widget) {
            $expression = preg_replace_callback(
                '/\{([a-z_]+)\}/',
                static fn (array $m): string => var_export($metrics[$m[1]] ?? null, true),
                $widget['formula']
            );
            try {
                $value = eval('return ' . $expression . ';');                     // SINK (step 3)
            } catch (\Throwable $e) {
                throw new UserError(sprintf("Widget '%s': %s", $widget['title'], $e->getMessage()));
            }
            $widgets[] = ['title' => $widget['title'], 'format' => $widget['format'], 'value' => self::cell($value)];
        }
        return self::view($record, true, $widgets);
    }
    // @endregion

    // @region secure
    public static function secureLint(array $params): array
    {
        $body = self::lintBody($params);
        // Widget labels get plain values only: no objects, no methods, no secrets.
        $tenant = ['name' => self::TENANT_NAME, 'currency' => 'GBP', 'sharing' => ['enabled' => true, 'link_ttl' => 86400]];
        return self::lint(new SecurityPolicy(self::TAGS, self::FILTERS, [], [], []), $body, ['tenant' => $tenant] + self::LINT_CONTEXT);
    }

    public static function secureView(array $params): array
    {
        [$record, $definition, $signed] = self::dashboard($params);
        // A signature says who shared a dashboard, not that its formulas are safe to run: every formula uses
        // the reporting expression language. Nothing is compiled to PHP or eval'd.
        return self::view($record, $signed, self::expressionWidgets($definition['widgets'], self::metrics($params)));
    }
    // @endregion

    // ------------------------------------------------------------------ helpers
    /** Formulas in the reporting expression language: arithmetic, comparisons, ternaries, round/min/max/abs. */
    private static function expressionWidgets(array $widgets, array $metrics): array
    {
        $language = new ReportExpressionLanguage();
        $out = [];
        foreach ($widgets as $widget) {
            try {
                $expression = $language->parse((string) preg_replace('/\{([a-z_]+)\}/', '$1', $widget['formula']), self::METRICS);
            } catch (\Throwable) {
                throw new UserError(sprintf("Widget '%s': the formula is not valid.", $widget['title']));
            }
            try {
                $value = $language->evaluate($expression, $metrics);
            } catch (\Throwable) {
                throw new UserError(sprintf("Widget '%s': the formula could not be calculated.", $widget['title']));
            }
            $out[] = ['title' => $widget['title'], 'format' => $widget['format'], 'value' => self::cell($value)];
        }
        return $out;
    }

    private static function lintBody(array $params): string
    {
        $body = Support::text($params, 'body', self::MAX_TEMPLATE);
        if (trim($body) === '') {
            throw new UserError('Enter a template.');
        }
        return $body;
    }

    /** Compile and render with strict variables; the answer is only whether that worked. */
    private static function lint(SecurityPolicy $policy, string $body, array $context): array
    {
        try {
            $twig = new Environment(new ArrayLoader(), ['autoescape' => 'html', 'cache' => false, 'strict_variables' => true]);
            $twig->addExtension(new SandboxExtension($policy, true));
            $twig->createTemplate($body, 'widget_label')->render($context);
            return ['ok' => true];
        } catch (\Throwable) {
            return ['ok' => false];
        }
    }

    /** @return array{0: array, 1: array, 2: bool} the record, its definition, whether its signature holds */
    private static function dashboard(array $params): array
    {
        $id = $params['id'] ?? '';
        $secret = self::shareSecret();
        foreach (self::dashboards($secret) as $record) {
            if (is_string($id) && $id !== '' && $record['id'] === $id) {
                return [$record, self::definition((string) $record['definition']), self::signed($record, $secret)];
            }
        }
        throw new UserError('Unknown dashboard.');
    }

    /** @return list<array<string, mixed>> the built-in dashboard, then the imported ones */
    private static function dashboards(string $secret): array
    {
        $text = (string) json_encode(self::BUILT_IN_DEFINITION, JSON_UNESCAPED_SLASHES);
        return array_merge([self::BUILT_IN + ['definition' => $text, 'signature' => Chain::sign($secret, $text)]], Chain::records(self::RECORDS));
    }

    private static function signed(array $record, string $secret): bool
    {
        return Chain::same($record['signature'] ?? '', Chain::sign($secret, (string) $record['definition']));
    }

    private static function view(array $record, bool $signed, array $widgets): array
    {
        return ['id' => (string) $record['id'], 'name' => (string) $record['name'], 'signed' => $signed, 'widgets' => $widgets];
    }

    /** @return array<string, int|float> */
    private static function metrics(array $params): array
    {
        $given = is_array($params['metrics'] ?? null) ? $params['metrics'] : [];
        $out = [];
        foreach (self::METRICS as $metric) {
            $value = $given[$metric] ?? 0;
            $out[$metric] = is_int($value) || is_float($value) ? $value : (is_numeric($value) ? $value + 0 : 0);
        }
        return $out;
    }

    /** @return array{title: string, widgets: list<array{title: string, formula: string, format: string}>} */
    private static function definition(string $text): array
    {
        $invalid = static fn (string $reason): UserError => new UserError("The dashboard definition is not valid: $reason.");
        if (trim($text) === '') {
            throw $invalid('it is empty');
        }
        $data = json_decode($text, true);
        if (!is_array($data)) {
            throw $invalid('it is not a JSON object');
        }
        $title = $data['title'] ?? null;
        if (!is_string($title) || trim($title) === '' || mb_strlen($title) > 120) {
            throw $invalid('it needs a title of up to 120 characters');
        }
        $widgets = $data['widgets'] ?? null;
        if (!is_array($widgets) || !array_is_list($widgets) || count($widgets) < 1 || count($widgets) > self::MAX_WIDGETS) {
            throw $invalid('it needs 1 to 12 widgets');
        }
        $out = [];
        foreach ($widgets as $i => $widget) {
            $n = $i + 1;
            if (!is_array($widget)) {
                throw $invalid("widget $n is not an object");
            }
            $widgetTitle = $widget['title'] ?? null;
            if (!is_string($widgetTitle) || trim($widgetTitle) === '' || mb_strlen($widgetTitle) > 120) {
                throw $invalid("widget $n needs a title of up to 120 characters");
            }
            $formula = $widget['formula'] ?? null;
            if (!is_string($formula) || trim($formula) === '' || mb_strlen($formula) > self::MAX_FORMULA) {
                throw $invalid("widget $n needs a formula of up to 500 characters");
            }
            $format = $widget['format'] ?? null;
            if (!is_string($format) || !in_array($format, self::FORMATS, true)) {
                throw $invalid("widget $n needs a format: number, percent or currency");
            }
            $out[] = ['title' => trim($widgetTitle), 'formula' => trim($formula), 'format' => $format];
        }
        return ['title' => trim($title), 'widgets' => $out];
    }

    private static function field(array $params, string $key, int $max, string $label, bool $required): string
    {
        $value = $params[$key] ?? '';
        if ($value === null) {
            $value = '';
        }
        if (!is_string($value)) {
            throw new UserError('The request contains an invalid value.');
        }
        $value = trim($value);
        if ($required && $value === '') {
            throw new UserError("Enter $label.");
        }
        if (mb_strlen($value) > $max) {
            throw new UserError(sprintf('The value for %s is too long.', $key === 'imported_by' ? 'imported by' : $key));
        }
        return $value;
    }

    private static function cell(mixed $value): mixed
    {
        if (is_float($value)) {
            return is_nan($value) || is_infinite($value) ? null : round($value, 2);
        }
        if ($value === null || is_scalar($value)) {
            return $value;
        }
        return json_encode($value, JSON_UNESCAPED_SLASHES | JSON_PARTIAL_OUTPUT_ON_ERROR) ?: null;
    }
}

/** The tenant as the dashboards service holds it (vulnerable build's widget label context). */
final class DashboardTenant
{
    public function __construct(private DashboardSharing $sharing)
    {
    }

    public function getName(): string
    {
        return InsSharedDashboards::TENANT_NAME;
    }

    public function getCurrency(): string
    {
        return 'GBP';
    }

    public function getSharing(): DashboardSharing
    {
        return $this->sharing;
    }
}

/** Dashboard sharing settings: whether links are on, how long they last, and the secret shares are signed with. */
final class DashboardSharing
{
    public function __construct(private string $shareSecret)
    {
    }

    public function isEnabled(): bool
    {
        return true;
    }

    public function getLinkTtl(): int
    {
        return 86400;
    }

    public function getShareSecret(): string
    {
        return $this->shareSecret;
    }
}

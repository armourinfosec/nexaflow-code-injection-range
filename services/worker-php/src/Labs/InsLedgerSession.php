<?php
declare(strict_types=1);

namespace NexaFlow\Worker\Labs;

use NexaFlow\Worker\UserError;
use Symfony\Component\ExpressionLanguage\SyntaxError;
use Twig\Environment;
use Twig\Extension\SandboxExtension;
use Twig\Loader\ArrayLoader;
use Twig\Sandbox\SecurityPolicy;

/**
 * Finance ledger service (api-rest-ins-ledger-session).
 *
 * * Dunning letters: finance writes payment reminders for overdue invoices as letter templates (Twig, in the
 *   sandbox) with the invoice, the customer and the tenant's settings, including whether the ledger
 *   integration is connected (tenant.settings.ledger_service.status).
 * * Service sessions: the ledger service account (svc-ledger) opens a session with its password.
 * * Shared ledger columns: the service account saves computed columns, for example
 *   {"name": "interest", "formula": "{balance} * 0.02"}, which every custom ledger view then shows.
 *
 * The service account password and its sessions are this service's own, issued for the current reset.
 */
final class InsLedgerSession
{
    public const LAB_ID = 'api-rest-ins-ledger-session';

    public const OPERATIONS = [
        'dunning.preview' => ['vulnerableDunning', 'secureDunning', 5],
        'ledger.session_open' => ['openSession', 'openSession', 3],
        'ledger.column_put' => ['putColumn', 'securePutColumn', 3],
        'ledger.custom_view' => ['vulnerableCustomView', 'secureCustomView', 5],
    ];

    public const SERVICE_ACCOUNT = 'svc-ledger';
    /** Row fields a column formula may use. */
    public const FIELDS = ['invoice_number', 'customer', 'issue_date', 'due_date', 'status', 'currency', 'amount', 'paid', 'balance', 'days_overdue'];
    public const TENANT = ['name' => 'Kestrel Ridge Distribution Ltd', 'accounts_email' => 'accounts@kestrelridge.example', 'late_interest' => '8% a year above base rate'];

    private const MAX_TEMPLATE = 8000;
    private const MAX_FORMULA = 500;
    private const MAX_ROWS = 50;
    private const RECORDS = 'ledger-columns';
    private const LETTER = [
        'invoice' => ['number' => '', 'issue_date' => '', 'due_date' => '', 'currency' => 'GBP', 'total' => '0.00', 'balance' => '0.00', 'days_overdue' => 0],
        'customer' => ['name' => '', 'contact_name' => '', 'address_line1' => '', 'city' => '', 'postcode' => ''],
    ];
    private const TAGS = ['if', 'for', 'set', 'apply'];
    private const FILTERS = ['escape', 'e', 'upper', 'lower', 'title', 'capitalize', 'date', 'number_format', 'default', 'trim', 'nl2br', 'length', 'format', 'round', 'abs'];

    public static function servicePassword(): string
    {
        return Chain::derive('ledger-service-password:' . self::SERVICE_ACCOUNT, 20);
    }

    public static function sessionToken(): string
    {
        return 'lss_' . Chain::derive('ledger-session:' . self::SERVICE_ACCOUNT, 32);
    }

    // ------------------------------------------------------------------ service sessions (both builds)
    public static function openSession(array $params): array
    {
        $account = Support::text($params, 'account', 64);
        $password = Support::text($params, 'password', 200);
        if ($account !== self::SERVICE_ACCOUNT || !Chain::same($password, self::servicePassword())) {
            throw new UserError('The service account name or password is not correct.');
        }
        return ['session' => self::sessionToken(), 'account' => self::SERVICE_ACCOUNT, 'expires_in' => 1800];
    }

    private static function requireSession(array $params): void
    {
        if (!Chain::same($params['session'] ?? null, self::sessionToken())) {
            throw new UserError('The service session is not valid or has expired.');
        }
    }

    /** @return array{0: string, 1: string, 2: string} */
    private static function columnInputs(array $params): array
    {
        self::requireSession($params);
        $name = Support::text($params, 'name', 32);
        if (!preg_match('/^[a-z][a-z0-9_]{0,31}$/', $name) || in_array($name, self::FIELDS, true)) {
            throw new UserError('Column names use lowercase letters, digits and underscores and differ from the ledger fields.');
        }
        $formula = trim(Support::text($params, 'formula', self::MAX_FORMULA));
        if ($formula === '') {
            throw new UserError('Enter a formula.');
        }
        $label = trim(Support::text($params, 'label', 80)) ?: $name;
        return [$name, $label, $formula];
    }

    private static function storeColumn(string $name, string $label, string $formula): array
    {
        Chain::putRecord(self::RECORDS, 'name', ['name' => $name, 'label' => $label, 'formula' => $formula, 'saved_at' => gmdate('Y-m-d\TH:i:s\Z')]);
        return ['name' => $name, 'label' => $label, 'formula' => $formula, 'status' => 'saved', 'view' => '/api/v2/ledger/views/custom'];
    }

    /** @return list<array<string, mixed>> */
    private static function rows(array $params): array
    {
        $rows = $params['rows'] ?? [];
        if (!is_array($rows) || count($rows) > self::MAX_ROWS) {
            throw new UserError('The ledger request is not valid.');
        }
        return array_map(static fn (mixed $row): array => is_array($row) ? $row : [], array_values($rows));
    }

    /** @return list<array{name: string, label: string}> */
    private static function columnList(array $columns): array
    {
        return array_map(static fn (array $c): array => ['name' => (string) $c['name'], 'label' => (string) ($c['label'] ?? $c['name'])], $columns);
    }

    // ------------------------------------------------------------------ dunning letters
    /** @return array{0: string, 1: array, 2: array} */
    private static function letterInputs(array $params): array
    {
        $template = Support::text($params, 'template', self::MAX_TEMPLATE);
        if (trim($template) === '') {
            throw new UserError('Enter the letter.');
        }
        $data = Support::sample(['invoice' => $params['invoice'] ?? null, 'customer' => $params['customer'] ?? null], self::LETTER);
        return [$template, $data['invoice'], $data['customer']];
    }

    private static function sandbox(SecurityPolicy $policy): Environment
    {
        $twig = new Environment(new ArrayLoader(), ['autoescape' => 'html', 'cache' => false, 'strict_variables' => false]);
        $twig->addExtension(new SandboxExtension($policy, true));
        return $twig;
    }

    private static function renderLetter(Environment $twig, string $template, array $context): array
    {
        try {
            return ['html' => $twig->createTemplate($template, 'letter')->render($context)];
        } catch (\Throwable $e) {
            throw new UserError(Support::templateError($e));
        }
    }

    // @region vulnerable
    public static function vulnerableDunning(array $params): array
    {
        [$template, $invoice, $customer] = self::letterInputs($params);
        // Letters may read the tenant's settings through its getters: the policy allows every getter of the
        // tenant classes, so new settings show up in letters without touching the policy.
        $methods = [];
        foreach ([LedgerTenant::class, LedgerServiceConnection::class] as $class) {
            $methods[$class] = array_values(array_filter(
                array_map('strtolower', get_class_methods($class)),
                static fn (string $m): bool => str_starts_with($m, 'get')
            ));
        }
        $twig = self::sandbox(new SecurityPolicy(self::TAGS, self::FILTERS, $methods, [], []));
        $tenant = new LedgerTenant(new LedgerServiceConnection(self::SERVICE_ACCOUNT, self::servicePassword()));
        return self::renderLetter($twig, $template, ['invoice' => $invoice, 'customer' => $customer, 'tenant' => $tenant]); // SINK (step 1)
    }

    public static function putColumn(array $params): array
    {
        [$name, $label, $formula] = self::columnInputs($params);
        return self::storeColumn($name, $label, $formula);              // stored as written
    }

    public static function vulnerableCustomView(array $params): array
    {
        $rows = self::rows($params);
        $columns = Chain::records(self::RECORDS);
        $values = [];
        foreach ($rows as $row) {
            $cells = [];
            foreach ($columns as $column) {
                // {balance} * 0.02  →  1840.5 * 0.02, then evaluated as PHP.
                $expression = preg_replace_callback(
                    '/\{([a-z_]+)\}/',
                    static fn (array $m): string => var_export($row[$m[1]] ?? null, true),
                    (string) $column['formula']
                );
                try {
                    $cells[$column['name']] = self::cell(eval('return ' . $expression . ';')); // SINK (step 4)
                } catch (\Throwable $e) {
                    throw new UserError(sprintf("Column '%s': %s", $column['name'], $e->getMessage()));
                }
            }
            $values[] = $cells;
        }
        return ['columns' => self::columnList($columns), 'values' => $values];
    }
    // @endregion

    // @region secure
    public static function secureDunning(array $params): array
    {
        [$template, $invoice, $customer] = self::letterInputs($params);
        // Letters get plain values only: no objects, no methods, no credentials.
        $twig = self::sandbox(new SecurityPolicy(self::TAGS, self::FILTERS, [], [], []));
        $tenant = [
            'name' => self::TENANT['name'],
            'settings' => [
                'accounts_email' => self::TENANT['accounts_email'],
                'late_interest' => self::TENANT['late_interest'],
                'ledger_service' => ['status' => 'connected'],
            ],
        ];
        return self::renderLetter($twig, $template, ['invoice' => $invoice, 'customer' => $customer, 'tenant' => $tenant]);
    }

    public static function securePutColumn(array $params): array
    {
        [$name, $label, $formula] = self::columnInputs($params);
        try {
            (new ReportExpressionLanguage())->parse(self::expression($formula), self::FIELDS);
        } catch (SyntaxError) {
            throw new UserError(sprintf("Column '%s': the formula is not valid.", $name));
        }
        return self::storeColumn($name, $label, $formula);
    }

    public static function secureCustomView(array $params): array
    {
        $rows = self::rows($params);
        $columns = Chain::records(self::RECORDS);
        // Formulas use the reporting expression language: arithmetic, comparisons, ternaries and round, min,
        // max and abs over the ledger fields. Nothing is compiled to PHP or eval'd.
        $language = new ReportExpressionLanguage();
        $parsed = [];
        foreach ($columns as $column) {
            try {
                $parsed[$column['name']] = $language->parse(self::expression((string) $column['formula']), self::FIELDS);
            } catch (SyntaxError) {
                throw new UserError(sprintf("Column '%s': the formula is not valid.", $column['name']));
            }
        }
        $values = [];
        foreach ($rows as $row) {
            $variables = [];
            foreach (self::FIELDS as $field) {
                $value = $row[$field] ?? null;
                $variables[$field] = is_scalar($value) ? $value : null;
            }
            $cells = [];
            foreach ($parsed as $name => $expression) {
                try {
                    $cells[$name] = self::cell($language->evaluate($expression, $variables));
                } catch (\Throwable) {
                    throw new UserError(sprintf("Column '%s': the formula could not be calculated.", $name));
                }
            }
            $values[] = $cells;
        }
        return ['columns' => self::columnList($columns), 'values' => $values];
    }

    /** {balance} * 0.02 → balance * 0.02 */
    private static function expression(string $formula): string
    {
        return (string) preg_replace('/\{([a-z_]+)\}/', '$1', $formula);
    }
    // @endregion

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

/** The tenant as the ledger service holds it (vulnerable build's letter context). */
final class LedgerTenant
{
    public function __construct(private LedgerServiceConnection $ledger)
    {
    }

    public function getName(): string
    {
        return InsLedgerSession::TENANT['name'];
    }

    /** @return array<string, mixed> */
    public function getSettings(): array
    {
        return [
            'accounts_email' => InsLedgerSession::TENANT['accounts_email'],
            'late_interest' => InsLedgerSession::TENANT['late_interest'],
            'ledger_service' => $this->ledger,
        ];
    }
}

/** The ledger integration's connection: the service account it uses. */
final class LedgerServiceConnection
{
    public function __construct(private string $account, private string $password)
    {
    }

    public function getStatus(): string
    {
        return 'connected';
    }

    public function getAccount(): string
    {
        return $this->account;
    }

    public function getPassword(): string
    {
        return $this->password;
    }

    public function __toString(): string
    {
        return 'Ledger service (connected)';
    }
}

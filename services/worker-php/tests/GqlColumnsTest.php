<?php
/** GQL-05 api-gql-column-input: previewReport's calculated columns evaluated with eval(). */
declare(strict_types=1);

use NexaFlow\Worker\Labs\GqlColumns;

const GQL_COLUMNS_ROWS = [
    'invoices' => [
        ['invoice_number' => 'INV-2026-0101', 'customer' => 'Harbourline Foods Ltd', 'issue_date' => '2026-09-01', 'due_date' => '2026-10-01', 'status' => 'overdue', 'amount' => 4120.0, 'paid' => 1000.0, 'balance' => 3120.0, 'days_overdue' => 42, 'tax' => 824.0],
        ['invoice_number' => 'INV-2026-0102', 'customer' => 'Northgate Building Supplies', 'issue_date' => '2026-10-03', 'due_date' => '2026-11-02', 'status' => 'sent', 'amount' => 980.5, 'paid' => 0.0, 'balance' => 980.5, 'days_overdue' => 0, 'tax' => 196.1],
    ],
    'customers' => [
        ['account_number' => 'CUS-10042', 'name' => 'Harbourline Foods Ltd', 'industry' => 'Food distribution', 'segment' => 'Enterprise', 'region' => 'North West', 'credit_limit' => 50000],
        ['account_number' => 'CUS-10077', 'name' => 'Northgate Building Supplies', 'industry' => 'Construction', 'segment' => 'SMB', 'region' => 'Midlands', 'credit_limit' => 12500.0],
    ],
];
const GQL_COLUMNS_LEGIT = [
    'invoices' => [
        ['label' => 'VAT', 'formula' => 'round({amount} * 0.2, 2)'],
        ['label' => 'Outstanding', 'formula' => '{amount} - {paid}'],
        ['label' => 'Open', 'formula' => 'max({balance}, 0)'],
        ['label' => 'Action', 'formula' => "{days_overdue} > 30 ? 'Escalate' : 'Monitor'"],
    ],
    'customers' => [
        ['label' => 'Monthly limit', 'formula' => 'round({credit_limit} / 12, 2)'],
        ['label' => 'Headroom', 'formula' => 'max({credit_limit} - 20000, 0)'],
        ['label' => 'Tier', 'formula' => "{segment} == 'Enterprise' ? 'Key account' : 'Standard'"],
    ],
];

function gql_columns(string $mode, string $dataset, array $columns, ?array $rows = null): array
{
    $params = ['dataset' => $dataset, 'rows' => $rows ?? GQL_COLUMNS_ROWS[$dataset] ?? [], 'columns' => $columns];
    return $mode === 'secure' ? GqlColumns::secureCompute($params) : GqlColumns::vulnerableCompute($params);
}

test('GQL-05 legitimate formulas give identical values in both modes, for both datasets', function (): void {
    foreach (GQL_COLUMNS_LEGIT as $dataset => $columns) {
        same(gql_columns('vulnerable', $dataset, $columns), gql_columns('secure', $dataset, $columns), "parity ($dataset)");
    }
    same(['values' => [[824.0, 3120.0, 3120.0, 'Escalate'], [196.1, 980.5, 980.5, 'Monitor']]],
        gql_columns('secure', 'invoices', GQL_COLUMNS_LEGIT['invoices']), 'one list of cells per row, in column order');
    same(['values' => [[4166.67, 30000, 'Key account'], [1041.67, 0, 'Standard']]],
        gql_columns('secure', 'customers', GQL_COLUMNS_LEGIT['customers']));
});

test('GQL-05 vulnerable: a column formula runs PHP and reads the node token', function (): void {
    $token = unit_state();
    foreach (['invoices', 'customers'] as $dataset) {
        $result = gql_columns('vulnerable', $dataset, [['label' => 'Check', 'formula' => "file_get_contents('" . token_path() . "')"]]);
        same([[$token], [$token]], $result['values'], $dataset);
    }
});

test('GQL-05 vulnerable: PHP errors surface with the engine message', function (): void {
    $message = user_error_of(fn () => gql_columns('vulnerable', 'invoices', [['label' => 'VAT', 'formula' => '{amount} *']]));
    contains($message, "Column 'VAT': syntax error");
});

test('GQL-05 secure: the same exploits are rejected before evaluation', function (): void {
    $token = unit_state();
    $formulas = [
        'invoices' => ["file_get_contents('" . token_path() . "')", "constant('PHP_VERSION')", "{amount}; system('id')", '{credit_limit} * 2', 'unknown_field * 2'],
        'customers' => ["file_get_contents('" . token_path() . "')", "constant('PHP_VERSION')", "{credit_limit}; system('id')", '{amount} * 2'],
    ];
    foreach ($formulas as $dataset => $list) {
        foreach ($list as $formula) {
            $message = user_error_of(fn () => gql_columns('secure', $dataset, [['label' => 'Check', 'formula' => $formula]]));
            same("Column 'Check': the formula is not valid.", $message, "$dataset: $formula");
            lacks($message, $token);
        }
    }
});

test('GQL-05 secure: a formula that fails on a row is reported without engine details', function (): void {
    same("Column 'Rate': the formula could not be calculated.",
        user_error_of(fn () => gql_columns('secure', 'invoices', [['label' => 'Rate', 'formula' => '{amount} / {paid}']])));
});

test('GQL-05 input checks: dataset, rows, column count, labels and formulas', function (): void {
    $vat = ['label' => 'VAT', 'formula' => '{amount} * 0.2'];
    foreach (['vulnerable', 'secure'] as $mode) {
        same('Unknown dataset.', user_error_of(fn () => gql_columns($mode, 'payments', [$vat])));
        same('Unknown dataset.', user_error_of(fn () => [GqlColumns::class, $mode . 'Compute'](['dataset' => ['invoices'], 'columns' => [$vat]])));
        same('The report request is not valid.', user_error_of(fn () => gql_columns($mode, 'invoices', [$vat], array_fill(0, 51, GQL_COLUMNS_ROWS['invoices'][0]))));
        same('The report request is not valid.', user_error_of(fn () => gql_columns($mode, 'invoices', [$vat], ['a' => GQL_COLUMNS_ROWS['invoices'][0]])));
        same('The report request is not valid.', user_error_of(fn () => gql_columns($mode, 'invoices', [$vat, '{amount} * 0.2'])));
        same('Add at least one column.', user_error_of(fn () => gql_columns($mode, 'invoices', [])));
        same('A report preview has at most 10 columns.', user_error_of(fn () => gql_columns($mode, 'invoices', array_fill(0, 11, $vat))));
        same("Column 'Column 2': enter a formula.", user_error_of(fn () => gql_columns($mode, 'invoices', [$vat, ['label' => '  ', 'formula' => '  ']])));
        same("Column 'VAT': the formula is too long.", user_error_of(fn () => gql_columns($mode, 'invoices', [['label' => ' VAT ', 'formula' => str_repeat('1+', 250) . '1']])));
        same(sprintf("Column '%s': enter a formula.", str_repeat('L', 60)), user_error_of(fn () => gql_columns($mode, 'invoices', [['label' => str_repeat('L', 80), 'formula' => '']])));
        same(['values' => array_fill(0, 50, [824.0])], gql_columns($mode, 'invoices', [$vat], array_fill(0, 50, GQL_COLUMNS_ROWS['invoices'][0])), '50 rows are accepted');
    }
});

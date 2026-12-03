<?php
/** REST-06 api-rest-ledger-cursor: computed ledger columns from the pagination cursor, evaluated with eval(). */
declare(strict_types=1);

use NexaFlow\Worker\Labs\LedgerCursor;

const LEDGER_ROWS = [
    ['invoice_number' => 'INV-2026-0101', 'customer' => 'Harbourline Foods Ltd', 'issue_date' => '2026-09-01', 'due_date' => '2026-10-01', 'status' => 'overdue', 'currency' => 'GBP', 'amount' => 4120.0, 'paid' => 1000.0, 'balance' => 3120.0, 'days_overdue' => 42],
    ['invoice_number' => 'INV-2026-0102', 'customer' => 'Northgate Building Supplies', 'issue_date' => '2026-10-03', 'due_date' => '2026-11-02', 'status' => 'sent', 'currency' => 'GBP', 'amount' => 980.5, 'paid' => 0.0, 'balance' => 980.5, 'days_overdue' => 0],
];

function ledger(string $mode, array $columns, array $rows = LEDGER_ROWS): array
{
    $params = ['rows' => $rows, 'columns' => $columns];
    return $mode === 'secure' ? LedgerCursor::secureCompute($params) : LedgerCursor::vulnerableCompute($params);
}

test('REST-06 legitimate columns give identical values in both modes', function (): void {
    $columns = ['vat' => '{amount} * 0.2', 'vat_rounded' => 'round({amount} * 0.2, 2)', 'open' => 'max({balance}, 0)',
                'action' => "{days_overdue} > 30 ? 'Escalate' : 'Monitor'"];
    $vulnerable = ledger('vulnerable', $columns);
    $secure = ledger('secure', $columns);
    same($vulnerable, $secure, 'parity');
    same(824.0, $secure['values'][0]['vat']);
    same(196.1, $secure['values'][1]['vat_rounded']);
    same(3120.0, $secure['values'][0]['open']);
    same('Escalate', $secure['values'][0]['action']);
    same('Monitor', $secure['values'][1]['action']);
    same(['vat', 'vat_rounded', 'open', 'action'], array_keys($secure['values'][1]), 'one object per row, in column order');
});

test('REST-06 no computed columns gives an empty values list', function (): void {
    same(['values' => []], ledger('vulnerable', []));
    same(['values' => []], ledger('secure', []));
});

test('REST-06 vulnerable: a column formula runs PHP and reads the node token', function (): void {
    $token = unit_state();
    $result = ledger('vulnerable', ['vat' => "file_get_contents('" . token_path() . "')"]);
    same($token, $result['values'][0]['vat']);
    same($token, $result['values'][1]['vat']);
});

test('REST-06 vulnerable: PHP errors surface with the engine message', function (): void {
    $message = user_error_of(fn () => ledger('vulnerable', ['vat' => '{amount} *']));
    contains($message, "Column 'vat': syntax error");
});

test('REST-06 secure: the same exploits are rejected before evaluation', function (): void {
    $token = unit_state();
    foreach ([
        "file_get_contents('" . token_path() . "')",
        'PHP_MAJOR_VERSION . "-" . {days_overdue}',
        "constant('PHP_VERSION')",
        "{amount}; system('id')",
        'unknown_field * 2',
    ] as $formula) {
        $message = user_error_of(fn () => ledger('secure', ['vat' => $formula]));
        same("Column 'vat': the formula is not valid.", $message, $formula);
        lacks($message, $token);
    }
});

test('REST-06 input checks: column names, empty and long formulas, shapes', function (): void {
    foreach (['vulnerable', 'secure'] as $mode) {
        same('Column names use lowercase letters, digits and underscores.', user_error_of(fn () => ledger($mode, ['VAT' => '{amount}'])));
        same("Column 'vat': enter a formula.", user_error_of(fn () => ledger($mode, ['vat' => '  '])));
        same("Column 'vat': the formula is too long.", user_error_of(fn () => ledger($mode, ['vat' => str_repeat('1+', 300) . '1'])));
        same('The ledger request is not valid.', user_error_of(fn () => ledger($mode, ['{amount}'])));
        same('The ledger request is not valid.', user_error_of(fn () => ledger($mode, ['a' => '1', 'b' => '1', 'c' => '1', 'd' => '1', 'e' => '1', 'f' => '1'])));
    }
});

<?php
/** CI-03 ci-php-report-formula: calculated report columns evaluated with eval(). */
declare(strict_types=1);

use NexaFlow\Worker\Labs\ReportFormula;

const REPORT_ROWS = [
    ['invoice_number' => 'INV-2026-0101', 'customer' => 'Harbourline Foods Ltd', 'issue_date' => '2026-09-01', 'due_date' => '2026-10-01', 'status' => 'overdue', 'amount' => 4120.0, 'paid' => 1000.0, 'balance' => 3120.0, 'days_overdue' => 42, 'tax' => 824.0],
    ['invoice_number' => 'INV-2026-0102', 'customer' => 'Northgate Building Supplies', 'issue_date' => '2026-10-03', 'due_date' => '2026-11-02', 'status' => 'sent', 'amount' => 980.5, 'paid' => 0.0, 'balance' => 980.5, 'days_overdue' => 0, 'tax' => 196.1],
];
const REPORT_COLUMNS = [
    ['label' => 'Gross', 'formula' => '{amount} * 1.18'],
    ['label' => 'Fee', 'formula' => 'round({amount} * 0.2, 2)'],
    ['label' => 'Outstanding', 'formula' => '{amount} - {paid}'],
    ['label' => 'Action', 'formula' => "{days_overdue} > 30 ? 'Escalate' : 'Monitor'"],
    ['label' => 'Open', 'formula' => 'max({balance}, 0)'],
];

function report(string $mode, array $params): array
{
    return $mode === 'secure' ? ReportFormula::secureCompute($params) : ReportFormula::vulnerableCompute($params);
}

test('CI-03 legitimate formulas give identical values in both modes', function (): void {
    $params = ['rows' => REPORT_ROWS, 'columns' => REPORT_COLUMNS];
    $vulnerable = report('vulnerable', $params);
    $secure = report('secure', $params);
    same($vulnerable, $secure, 'parity');
    same(824.0, $secure['values'][0][1]);
    same(3120.0, $secure['values'][0][2]);
    same('Escalate', $secure['values'][0][3]);
    same('Monitor', $secure['values'][1][3]);
});

test('CI-03 vulnerable: a formula runs PHP and reads the node token', function (): void {
    $token = unit_state();
    $result = report('vulnerable', ['rows' => REPORT_ROWS, 'columns' => [['label' => 'Check', 'formula' => "file_get_contents('" . token_path() . "')"]]]);
    same($token, $result['values'][0][0]);
});

test('CI-03 vulnerable: placeholders are spliced into PHP source', function (): void {
    $result = report('vulnerable', ['rows' => REPORT_ROWS, 'columns' => [['label' => 'Ver', 'formula' => 'PHP_MAJOR_VERSION . "-" . {days_overdue}']]]);
    same('8-42', $result['values'][0][0]);
});

test('CI-03 vulnerable: PHP errors surface with the engine message', function (): void {
    $message = user_error_of(fn () => report('vulnerable', ['rows' => REPORT_ROWS, 'columns' => [['label' => 'Gross', 'formula' => '{amount} *']]]));
    contains($message, "Column 'Gross': syntax error");
});

test('CI-03 secure: the same exploits are rejected before evaluation', function (): void {
    $token = unit_state();
    foreach ([
        "file_get_contents('" . token_path() . "')",
        'PHP_MAJOR_VERSION . "-" . {days_overdue}',
        "constant('PHP_VERSION')",
        "{amount}; system('id')",
        'unknown_field * 2',
    ] as $formula) {
        $message = user_error_of(fn () => report('secure', ['rows' => REPORT_ROWS, 'columns' => [['label' => 'Check', 'formula' => $formula]]]));
        same("Column 'Check': the formula is not valid.", $message, $formula);
        lacks($message, $token);
    }
});

test('CI-03 secure: only scalar row values reach the expression language', function (): void {
    $rows = [['amount' => ['nested' => 1], 'paid' => 2.0]];
    $result = report('secure', ['rows' => $rows, 'columns' => [['label' => 'A', 'formula' => '{paid} * 2']]]);
    same(4.0, $result['values'][0][0]);
});

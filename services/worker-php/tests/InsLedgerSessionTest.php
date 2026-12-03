<?php
/** REST-INS-03 api-rest-ins-ledger-session: a dunning letter leaks the ledger service password, a stored column runs as PHP. */
declare(strict_types=1);

use NexaFlow\Worker\Labs\InsLedgerSession;

const DUNNING_INVOICE = ['number' => 'INV-2026-0098', 'issue_date' => '02 Sep 2026', 'due_date' => '02 Oct 2026', 'currency' => 'GBP', 'total' => '2,410.00', 'balance' => '2,410.00', 'days_overdue' => 62];
const DUNNING_CUSTOMER = ['name' => 'Northgate Building Supplies', 'contact_name' => 'Ruth Okonjo', 'address_line1' => '14 Mill Lane', 'city' => 'Leeds', 'postcode' => 'LS1 4AB'];
const DUNNING_LETTER = '<p>Dear {{ customer.contact_name }},</p><p>Invoice {{ invoice.number }} ({{ invoice.currency }} {{ invoice.balance }}) is {{ invoice.days_overdue }} days overdue.{% if invoice.days_overdue > 60 %} Final reminder.{% endif %}</p><p>Interest: {{ tenant.settings.late_interest }}. {{ tenant.settings.accounts_email }}. Ledger: {{ tenant.settings.ledger_service.status }}</p><p>{{ tenant.name|upper }}</p>';
const INS_LEDGER_ROWS = [
    ['invoice_number' => 'INV-2026-0098', 'customer' => 'Northgate', 'status' => 'overdue', 'currency' => 'GBP', 'amount' => 2410.0, 'paid' => 0.0, 'balance' => 2410.0, 'days_overdue' => 62],
    ['invoice_number' => 'INV-2026-0142', 'customer' => 'Harbourline', 'status' => 'sent', 'currency' => 'GBP', 'amount' => 1840.5, 'paid' => 840.5, 'balance' => 1000.0, 'days_overdue' => 0],
];

function dunning(string $mode, string $template): array
{
    $params = ['template' => $template, 'invoice' => DUNNING_INVOICE, 'customer' => DUNNING_CUSTOMER];
    return $mode === 'secure' ? InsLedgerSession::secureDunning($params) : InsLedgerSession::vulnerableDunning($params);
}

function ledger_put(string $mode, string $session, string $name, string $formula): array
{
    $params = ['session' => $session, 'name' => $name, 'label' => ucfirst($name), 'formula' => $formula];
    return $mode === 'secure' ? InsLedgerSession::securePutColumn($params) : InsLedgerSession::putColumn($params);
}

function ledger_view(string $mode): array
{
    $params = ['rows' => INS_LEDGER_ROWS];
    return $mode === 'secure' ? InsLedgerSession::secureCustomView($params) : InsLedgerSession::vulnerableCustomView($params);
}

test('REST-INS-03 legitimate letters, sessions and columns behave the same in both builds', function (): void {
    foreach (['vulnerable', 'secure'] as $mode) {
        unit_state();
        $html = dunning($mode, DUNNING_LETTER)['html'];
        same(dunning('vulnerable', DUNNING_LETTER), dunning('secure', DUNNING_LETTER), 'letter parity');
        contains($html, '<p>Dear Ruth Okonjo,</p><p>Invoice INV-2026-0098 (GBP 2,410.00) is 62 days overdue. Final reminder.</p>');
        contains($html, 'Ledger: connected</p><p>KESTREL RIDGE DISTRIBUTION LTD</p>');
        contains(user_error_of(fn () => InsLedgerSession::openSession(['account' => 'svc-ledger', 'password' => 'wrong'])), 'not correct');
        contains(user_error_of(fn () => InsLedgerSession::openSession(['account' => 'admin', 'password' => InsLedgerSession::servicePassword()])), 'not correct');
        $session = InsLedgerSession::openSession(['account' => 'svc-ledger', 'password' => InsLedgerSession::servicePassword()]);
        same(InsLedgerSession::sessionToken(), $session['session']);
        contains(user_error_of(fn () => ledger_put($mode, 'lss_' . str_repeat('0', 32), 'interest', '{balance} * 0.02')), 'session');
        same([[], []], [ledger_view($mode)['columns'], array_filter(ledger_view($mode)['values'])], 'no columns yet');
        same('saved', ledger_put($mode, $session['session'], 'interest', '{balance} * 0.02')['status']);
        ledger_put($mode, $session['session'], 'chase', '{days_overdue} > 30 ? 1 : 0');
        $view = ledger_view($mode);
        same([['name' => 'interest', 'label' => 'Interest'], ['name' => 'chase', 'label' => 'Chase']], $view['columns'], $mode);
        same([['interest' => 48.2, 'chase' => 1], ['interest' => 20.0, 'chase' => 0]], $view['values'], $mode);
        contains(user_error_of(fn () => ledger_put($mode, $session['session'], 'balance', '1')), 'Column names');
    }
});

test('REST-INS-03 vulnerable: the chain reaches the node token', function (): void {
    $token = unit_state();
    $password = dunning('vulnerable', '{{ tenant.settings.ledger_service.password }}')['html'];
    same(InsLedgerSession::servicePassword(), $password);
    lacks($password, $token);
    $session = InsLedgerSession::openSession(['account' => 'svc-ledger', 'password' => $password])['session'];
    ledger_put('vulnerable', $session, 'audit', "file_get_contents('" . token_path() . "')");
    $view = ledger_view('vulnerable');
    same($token, $view['values'][0]['audit']);
});

test('REST-INS-03 secure: no credentials in letters, formulas never run as PHP', function (): void {
    $token = unit_state();
    $password = InsLedgerSession::servicePassword();
    foreach (['{{ tenant.settings.ledger_service.password }}', '{{ tenant.settings.ledger_service.account }}', '{% for key, value in tenant.settings %}{{ key }} {% endfor %}'] as $template) {
        lacks(dunning('secure', $template)['html'], $password, $template);
    }
    // The secure letter gets plain arrays: there is no method to call, so the getter renders nothing.
    same('', dunning('secure', '{{ tenant.settings.ledger_service.getPassword() }}')['html']);
    same('[connected] []', dunning('secure', '[{{ tenant.settings.ledger_service.status }}] [{{ tenant.settings.ledger_service.password }}]')['html']);
    $session = InsLedgerSession::openSession(['account' => 'svc-ledger', 'password' => $password])['session'];
    $exploit = "file_get_contents('" . token_path() . "')";
    contains(user_error_of(fn () => ledger_put('secure', $session, 'audit', $exploit)), 'not valid');
    ledger_put('vulnerable', $session, 'audit', $exploit);        // stored before the switch to the secure build
    $message = user_error_of(fn () => ledger_view('secure'));
    contains($message, "Column 'audit'");
    lacks($message, $token);
});

test('REST-INS-03 vulnerable: the letter sandbox still refuses non-getter methods', function (): void {
    unit_state();
    contains(user_error_of(fn () => dunning('vulnerable', '{{ tenant.settings.ledger_service.__toString() }}')), 'Template error');
    contains(user_error_of(fn () => dunning('vulnerable', "{{ ['id']|map('system')|join }}")), 'Template error');
});

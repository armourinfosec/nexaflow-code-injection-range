<?php
/** GQL-VH-03 api-gql-vh-literal-escapes: a merge-tag email block reaches the ERP connector's API key. */
declare(strict_types=1);

use NexaFlow\Worker\Labs\VhEmailBlocks;
use NexaFlow\Worker\State;

const EMAIL_BLOCK_KEY = 'erp-7f3c91d2a4b86e05c1d9f2a7';
const EMAIL_BLOCK_SAMPLE = [
    'contact' => ['first_name' => 'Ruth', 'last_name' => 'Okonjo', 'company' => 'Northgate Building Supplies', 'email' => 'ruth.okonjo@northgate.example'],
    'campaign' => ['name' => 'Winter restock', 'offer_code' => 'RESTOCK15', 'expires' => '2026-12-31'],
    'sender' => ['name' => 'Leo Martins & Co', 'company' => 'Kestrel Ridge Distribution Ltd', 'email' => 'leo.martins@kestrelridge.example'],
];

function email_block(string $mode, string $body): array
{
    $params = ['body' => $body, 'sample' => EMAIL_BLOCK_SAMPLE];
    return $mode === 'secure' ? VhEmailBlocks::securePreview($params) : VhEmailBlocks::vulnerablePreview($params);
}

function email_block_seed(): void
{
    unit_state();
    State::reset(bin2hex(random_bytes(16)), ['erp_api_key' => EMAIL_BLOCK_KEY]);
}

test('GQL-VH-03 legitimate blocks render the same in both builds', function (): void {
    email_block_seed();
    $body = 'Hi {contact.first_name}, your code {campaign.offer_code} is waiting. <b>{sender.name}</b>';
    $html = email_block('vulnerable', $body)['html'];
    same(email_block('vulnerable', $body), email_block('secure', $body), 'parity');
    same('<div class="nf-email-block">Hi Ruth, your code RESTOCK15 is waiting. <b>Leo Martins &amp; Co</b></div>', $html);
    $footer = '{tenant.name} | {tenant.website} | {% if campaign.expires %}Ends {{ campaign.expires|date("j M Y") }}{% endif %}';
    same(email_block('vulnerable', $footer), email_block('secure', $footer), 'footer parity');
    contains(email_block('secure', $footer)['html'], 'Kestrel Ridge Distribution Ltd | www.kestrelridge.example | Ends 31 Dec 2026');
    contains(user_error_of(fn () => email_block('secure', '  ')), 'Enter the email block');
});

test('GQL-VH-03 vulnerable: the tenant record reaches the ERP API key', function (): void {
    email_block_seed();
    foreach (['{{ tenant.connectors.erp.credentials.api_key }}', '{tenant.connectors.erp.credentials.api_key}'] as $body) {
        same('<div class="nf-email-block">' . EMAIL_BLOCK_KEY . '</div>', email_block('vulnerable', $body)['html'], $body);
    }
    // Without a seed the service derives its own key for the reset.
    unit_state();
    $derived = VhEmailBlocks::erpApiKey();
    check(preg_match('/^erp-[0-9a-f]{24}$/', $derived) === 1, "derived key $derived");
    contains(email_block('vulnerable', '{tenant.connectors.erp.credentials.api_key}')['html'], $derived);
});

test('GQL-VH-03 secure: blocks see three tenant values and no connector', function (): void {
    email_block_seed();
    foreach (['{{ tenant.connectors.erp.credentials.api_key }}', '{tenant.connectors.erp.credentials.api_key}', '{% for k, v in tenant %}{{ k }}={{ v }};{% endfor %}'] as $body) {
        lacks(email_block('secure', $body)['html'], EMAIL_BLOCK_KEY, $body);
    }
    same('<div class="nf-email-block">name;website;support_email;</div>', email_block('secure', '{% for k, v in tenant %}{{ k }};{% endfor %}')['html']);
});

test('GQL-VH-03 both builds: the sandbox refuses other filters and functions; errors differ', function (): void {
    email_block_seed();
    $refused = '{{ [1]|filter(v => v) }}';
    contains(user_error_of(fn () => email_block('vulnerable', $refused)), 'Template error: Filter "filter" is not allowed');
    same('The block could not be rendered.', user_error_of(fn () => email_block('secure', $refused)));
    contains(user_error_of(fn () => email_block('vulnerable', "{{ range(1, 3)|join(',') }}")), 'Template error: Function "range" is not allowed');
    contains(user_error_of(fn () => email_block('vulnerable', '{{ tenant.name|raw }}')), 'Template error: Filter "raw" is not allowed');
    contains(user_error_of(fn () => email_block('vulnerable', 'Hi {% if %}')), 'Template error:');
    same('The block could not be rendered.', user_error_of(fn () => email_block('secure', 'Hi {% if %}')));
});

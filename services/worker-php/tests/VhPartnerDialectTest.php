<?php
/** REST-VH-01 api-rest-vh-legacy-dialect: the legacy dialect compiles partner messages as Twig with [[ ]] delimiters. */
declare(strict_types=1);

use NexaFlow\Worker\Labs\VhPartnerDialect;

const DIALECT_SAMPLE = [
    'customer' => ['first_name' => 'Jordan', 'last_name' => 'Ellis', 'company' => 'Harbourline Foods & Co', 'email' => 'jordan.ellis@harbourline.example'],
    'invoice' => ['number' => 'INV-2026-0142', 'total' => '4,860.00', 'currency' => 'GBP', 'due_date' => '2026-12-15'],
    'sender' => ['name' => 'Accounts Receivable', 'company' => 'Kestrel Ridge Distribution Ltd', 'support_email' => 'accounts@kestrelridge.example'],
];

function dialect_render(string $mode, string $dialect, string $body, string $format = 'json', string $subject = 'Invoice {invoice.number}'): array
{
    $params = ['format' => $format, 'dialect' => $dialect, 'subject' => $subject, 'body' => $body, 'sample' => DIALECT_SAMPLE];
    return $mode === 'secure' ? VhPartnerDialect::secureRender($params) : VhPartnerDialect::vulnerableRender($params);
}

test('REST-VH-01 legitimate messages render identically in both dialects, formats and builds', function (): void {
    foreach (VhPartnerDialect::FORMATS as $format) {
        foreach (VhPartnerDialect::DIALECTS as $dialect) {
            $body = 'Hi {customer.first_name}, invoice {invoice.number} is due.';
            $vulnerable = dialect_render('vulnerable', $dialect, $body, $format);
            same($vulnerable, dialect_render('secure', $dialect, $body, $format), "parity ($format, $dialect)");
            same('Invoice INV-2026-0142', $vulnerable['subject']);
            contains($vulnerable['html'], '<p>Hi Jordan, invoice INV-2026-0142 is due.</p>');
            contains($vulnerable['html'], 'Harbourline Foods &amp; Co');
            contains($vulnerable['html'], "$dialect templates");
        }
    }
    $legacy = 'Dear [[ customer.first_name ]], [[ invoice.currency ]] [[ invoice.total ]] is due.';
    same(dialect_render('vulnerable', 'legacy', $legacy), dialect_render('secure', 'legacy', $legacy), 'legacy tags');
    contains(dialect_render('secure', 'legacy', $legacy)['html'], '<p>Dear Jordan, GBP 4,860.00 is due.</p>');
});

test('REST-VH-01 the standard dialect never compiles anything, in either build', function (): void {
    foreach (['vulnerable', 'secure'] as $mode) {
        foreach (['{{ 4817*2903 }}', '[[ 4817*2903 ]]', '{% if 1 %}x{% endif %}'] as $body) {
            $html = dialect_render($mode, 'standard', $body)['html'];
            lacks($html, '13983751', "$mode $body");
        }
    }
});

test('REST-VH-01 vulnerable: the legacy dialect computes the designated product and fingerprints as Twig', function (): void {
    $html = dialect_render('vulnerable', 'legacy', 'Ref [[ 4817*2903 ]]', 'xml')['html'];
    contains($html, '<p>Ref 13983751</p>');
    contains(dialect_render('vulnerable', 'legacy', "[[ 7*'7' ]] [% if 1 %]yes[% endif %][# note #]")['html'], '<p>49 yes</p>');
    contains(user_error_of(fn () => dialect_render('vulnerable', 'legacy', 'Total [[ 7*7 ]')), 'Template error: ');
    foreach (['{{', '{%', '{#'] as $blocked) {           // what the v3 firewall refuses never appears
        lacks('Ref [[ 4817*2903 ]]', $blocked);
    }
});

test('REST-VH-01 secure: legacy expressions stay literal text', function (): void {
    foreach (['Ref [[ 4817*2903 ]]', "[[ 7*'7' ]]", "[[ ['id']|map('system')|join ]]", '[% if 1 %]x[% endif %]'] as $body) {
        $html = dialect_render('secure', 'legacy', $body)['html'];
        lacks($html, '13983751', $body);
        lacks($html, '49', $body);
        contains($html, htmlspecialchars($body, ENT_QUOTES | ENT_SUBSTITUTE | ENT_HTML5, 'UTF-8'), $body);
    }
});

test('REST-VH-01 unknown dialects and formats are refused', function (): void {
    contains(user_error_of(fn () => dialect_render('vulnerable', 'twig', 'x')), 'dialect');
    contains(user_error_of(fn () => dialect_render('secure', 'standard', 'x', 'yaml')), 'format');
});

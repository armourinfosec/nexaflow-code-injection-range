<?php
/** SSTI-02 ssti-basic-email-preview: Twig compiled from a merge-tag e-mail body. */
declare(strict_types=1);

use NexaFlow\Worker\Labs\EmailPreview;

const EMAIL_SAMPLE = [
    'customer' => ['first_name' => 'Jordan', 'last_name' => 'Ellis', 'company' => 'Harbourline Foods & Co', 'email' => 'jordan.ellis@harbourline.example'],
    'invoice' => ['number' => 'INV-2026-0142', 'total' => '4,860.00', 'currency' => 'GBP', 'due_date' => '2026-12-15'],
    'sender' => ['name' => 'Accounts Receivable', 'company' => 'Kestrel Ridge Distribution Ltd', 'support_email' => 'accounts@kestrelridge.example'],
];
const EMAIL_LEGIT = [
    'subject' => 'Reminder: invoice {invoice.number} is due on {invoice.due_date}',
    'body' => "Hi {customer.first_name},\n\nThis is a friendly reminder that {customer.company} invoice {invoice.number} for {invoice.currency} {invoice.total} is due on {invoice.due_date}.\nIf you have already paid, please ignore this message.\n\nKind regards,\n{sender.name}\n{sender.company}",
    'sample' => EMAIL_SAMPLE,
];

function email(string $mode, array $params): array
{
    return $mode === 'secure' ? EmailPreview::securePreview($params) : EmailPreview::vulnerablePreview($params);
}

test('SSTI-02 legitimate merge tags render identically in both modes', function (): void {
    $vulnerable = email('vulnerable', EMAIL_LEGIT);
    $secure = email('secure', EMAIL_LEGIT);
    same($vulnerable, $secure, 'parity');
    same('Reminder: invoice INV-2026-0142 is due on 2026-12-15', $secure['subject']);
    contains($secure['html'], '<p>Hi Jordan,</p>');
    contains($secure['html'], 'GBP 4,860.00 is due on 2026-12-15');
    contains($secure['html'], 'Harbourline Foods &amp; Co', 'values are HTML-encoded');
});

test('SSTI-02 vulnerable: the server computes the designated product a*b', function (): void {
    $a = random_int(1000, 9999);
    $b = random_int(1000, 9999);
    $result = email('vulnerable', ['subject' => 'Statement', 'body' => "Hi {customer.first_name}, ref {{{$a}*{$b}}}", 'sample' => EMAIL_SAMPLE]);
    contains($result['html'], (string) ($a * $b));
});

test("SSTI-02 vulnerable: {{7*'7'}} renders 49 (Twig, where Jinja2 gives 7777777)", function (): void {
    $result = email('vulnerable', ['subject' => 'x', 'body' => "{{7*7}} {{7*'7'}}", 'sample' => EMAIL_SAMPLE]);
    contains($result['html'], '<p>49 49</p>');
});

test('SSTI-02 vulnerable: Twig syntax errors surface with the engine message', function (): void {
    $message = user_error_of(fn () => email('vulnerable', ['subject' => 'x', 'body' => 'Total {{ 7*7 }', 'sample' => EMAIL_SAMPLE]));
    contains($message, 'Template error: ');
    contains($message, '(line 1)');
});

test('SSTI-02 vulnerable: callable strings reach PHP (map file_get_contents reads the node token)', function (): void {
    $token = unit_state();
    $result = email('vulnerable', ['subject' => 'x', 'body' => "{{ ['" . token_path() . "']|map('file_get_contents')|join }}", 'sample' => EMAIL_SAMPLE]);
    contains($result['html'], $token);
});

test('SSTI-02 secure: the same payloads stay literal text', function (): void {
    $token = unit_state();
    $a = random_int(1000, 9999);
    $b = random_int(1000, 9999);
    $payloads = [
        "ref {{{$a}*{$b}}}",
        "{{7*7}} {{7*'7'}}",
        "{{ ['" . token_path() . "']|map('file_get_contents')|join }}",
        'Total {{ 7*7 }',
    ];
    foreach ($payloads as $payload) {
        $result = email('secure', ['subject' => $payload, 'body' => $payload, 'sample' => EMAIL_SAMPLE]);
        lacks($result['html'], (string) ($a * $b));
        if (!str_contains($payload, '49')) {   // random operands can contain "49" (printed literally)
            lacks($result['html'], '49');
        }
        lacks($result['html'], $token);
        contains($result['html'], '{{', 'payload shown as written');
    }
});

test('SSTI-02 secure: unknown merge tags stay as written', function (): void {
    $result = email('secure', ['subject' => 'x', 'body' => 'Hi {customer.phone} {customer.first_name}', 'sample' => EMAIL_SAMPLE]);
    contains($result['html'], 'Hi {customer.phone} Jordan');
});

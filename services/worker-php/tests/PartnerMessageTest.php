<?php
/** REST-02 api-rest-partner-message: the legacy XML format compiles the message body as Twig. */
declare(strict_types=1);

use NexaFlow\Worker\Labs\PartnerMessage;

const PARTNER_SAMPLE = [
    'customer' => ['first_name' => 'Jordan', 'last_name' => 'Ellis', 'company' => 'Harbourline Foods & Co', 'email' => 'jordan.ellis@harbourline.example'],
    'invoice' => ['number' => 'INV-2026-0142', 'total' => '4,860.00', 'currency' => 'GBP', 'due_date' => '2026-12-15'],
    'sender' => ['name' => 'Accounts Receivable', 'company' => 'Kestrel Ridge Distribution Ltd', 'support_email' => 'accounts@kestrelridge.example'],
];
const PARTNER_LEGIT_BODY = 'Hi {customer.first_name}, invoice {invoice.number} is due.';
const PARTNER_EXPLOIT = '{{ 4817*2903 }}';
const PARTNER_PRODUCT = '13983751';

function partner(string $mode, string $format, string $body, string $subject = 'Invoice {invoice.number}'): array
{
    $params = ['format' => $format, 'subject' => $subject, 'body' => $body, 'sample' => PARTNER_SAMPLE];
    return $mode === 'secure' ? PartnerMessage::securePreview($params) : PartnerMessage::vulnerablePreview($params);
}

test('REST-02 legitimate merge tags render identically in every format and both modes', function (): void {
    foreach (PartnerMessage::FORMATS as $format) {
        $vulnerable = partner('vulnerable', $format, PARTNER_LEGIT_BODY);
        $secure = partner('secure', $format, PARTNER_LEGIT_BODY);
        same($vulnerable, $secure, "parity ($format)");
        same($format, $secure['format']);
        same('Invoice INV-2026-0142', $secure['subject']);
        contains($secure['html'], '<p>Hi Jordan, invoice INV-2026-0142 is due.</p>', $format);
        contains($secure['html'], 'Harbourline Foods &amp; Co', 'values are HTML-encoded');
    }
});

test('REST-02 vulnerable: the XML format computes the designated product', function (): void {
    $result = partner('vulnerable', 'xml', PARTNER_EXPLOIT);
    contains($result['html'], PARTNER_PRODUCT);
    lacks($result['html'], '{{');
    $a = random_int(1000, 9999);
    $b = random_int(1000, 9999);
    contains(partner('vulnerable', 'xml', "ref {{{$a}*{$b}}}")['html'], (string) ($a * $b));
});

test("REST-02 vulnerable: {{7*'7'}} renders 49 on the XML format (Twig)", function (): void {
    contains(partner('vulnerable', 'xml', "{{7*7}} {{7*'7'}}")['html'], '<p>49 49</p>');
});

test('REST-02 vulnerable: Twig errors on the XML format surface with the engine message', function (): void {
    $message = user_error_of(fn () => partner('vulnerable', 'xml', 'Total {{ 7*7 }'));
    contains($message, 'Template error: ');
    contains($message, '(line 1)');
});

test('REST-02 vulnerable: the XML format reaches PHP callables (map file_get_contents reads the node token)', function (): void {
    $token = unit_state();
    $result = partner('vulnerable', 'xml', "{{ ['" . token_path() . "']|map('file_get_contents')|join }}");
    contains($result['html'], $token);
});

test('REST-02 vulnerable: JSON and form bodies use the merge-tag renderer (literal text)', function (): void {
    foreach (['json', 'form'] as $format) {
        $result = partner('vulnerable', $format, PARTNER_EXPLOIT);
        lacks($result['html'], PARTNER_PRODUCT, $format);
        contains($result['html'], PARTNER_EXPLOIT, $format);
    }
});

test('REST-02 secure: the same payloads stay literal text in every format', function (): void {
    $token = unit_state();
    $payloads = [PARTNER_EXPLOIT, "{{7*7}} {{7*'7'}}", "{{ ['" . token_path() . "']|map('file_get_contents')|join }}", 'Total {{ 7*7 }'];
    foreach (PartnerMessage::FORMATS as $format) {
        foreach ($payloads as $payload) {
            $result = partner('secure', $format, $payload, $payload);
            lacks($result['html'], PARTNER_PRODUCT);
            if (!str_contains($payload, '49')) {   // the random token path can contain "49" (printed literally)
                lacks($result['html'], '49');
            }
            lacks($result['html'], $token);
            contains($result['html'], '{{', 'payload shown as written');
        }
    }
    contains(partner('secure', 'xml', PARTNER_EXPLOIT)['html'], PARTNER_EXPLOIT);
});

test('REST-02 input checks: format, empty body and length', function (): void {
    foreach (['vulnerable', 'secure'] as $mode) {
        same('The message format is not supported.', user_error_of(fn () => partner($mode, 'yaml', PARTNER_LEGIT_BODY)));
        same('Enter a message body.', user_error_of(fn () => partner($mode, 'json', "  \n")));
        contains(user_error_of(fn () => partner($mode, 'xml', str_repeat('a', 20001))), 'too long');
    }
});

<?php
/** SOAP-02 api-soap-email-action: the PreviewEmail operation compiles the message as Twig. */
declare(strict_types=1);

use NexaFlow\Worker\Labs\SoapEmailPreview;

const SOAP_EMAIL_SAMPLE = [
    'customer' => ['first_name' => 'Jordan', 'last_name' => 'Ellis', 'company' => 'Harbourline Foods & Co', 'email' => 'jordan.ellis@harbourline.example'],
    'invoice' => ['number' => 'INV-2026-0142', 'total' => '4,860.00', 'currency' => 'GBP', 'due_date' => '2026-12-15'],
    'sender' => ['name' => 'Accounts Receivable', 'company' => 'Kestrel Ridge Distribution Ltd', 'support_email' => 'accounts@kestrelridge.example'],
];
const SOAP_EMAIL_LEGIT = 'Hi {customer.first_name}, invoice {invoice.number} for {invoice.total} is attached.';
const SOAP_EMAIL_EXPLOIT = '{{ 4817*2903 }}';
const SOAP_EMAIL_PRODUCT = '13983751';

function soap_email(string $mode, string $operation, string $body, string $subject = 'Invoice {invoice.number}'): array
{
    $params = ['operation' => $operation, 'subject' => $subject, 'body' => $body, 'sample' => SOAP_EMAIL_SAMPLE];
    return $mode === 'secure' ? SoapEmailPreview::securePreview($params) : SoapEmailPreview::vulnerablePreview($params);
}

test('SOAP-02 legitimate merge tags render identically for both operations and both modes', function (): void {
    foreach (SoapEmailPreview::RENDERERS as $operation) {
        $vulnerable = soap_email('vulnerable', $operation, SOAP_EMAIL_LEGIT);
        $secure = soap_email('secure', $operation, SOAP_EMAIL_LEGIT);
        same($vulnerable, $secure, "parity ($operation)");
        same('Invoice INV-2026-0142', $secure['subject']);
        contains($secure['html'], '<p>Hi Jordan, invoice INV-2026-0142 for 4,860.00 is attached.</p>', $operation);
        contains($secure['html'], 'Harbourline Foods &amp; Co', 'values are HTML-encoded');
    }
});

test('SOAP-02 vulnerable: PreviewEmail computes the designated product', function (): void {
    $result = soap_email('vulnerable', 'PreviewEmail', SOAP_EMAIL_EXPLOIT);
    contains($result['html'], SOAP_EMAIL_PRODUCT);
    lacks($result['html'], '{{');
    $a = random_int(1000, 9999);
    $b = random_int(1000, 9999);
    contains(soap_email('vulnerable', 'PreviewEmail', "Ref {{{$a}*{$b}}}")['html'], (string) ($a * $b));
    contains(soap_email('vulnerable', 'PreviewEmail', 'x', "{{ 7*'7' }}")['subject'], '49');
});

test('SOAP-02 vulnerable: PreviewEmail reports Twig errors with the engine message', function (): void {
    $message = user_error_of(fn () => soap_email('vulnerable', 'PreviewEmail', 'Total {{ 7*7 }'));
    contains($message, 'Template error: ');
    contains($message, '(line 1)');
});

test('SOAP-02 vulnerable: PreviewEmail reaches PHP callables (map file_get_contents reads the node token)', function (): void {
    $token = unit_state();
    $result = soap_email('vulnerable', 'PreviewEmail', "{{ ['" . token_path() . "']|map('file_get_contents')|join }}");
    contains($result['html'], $token);
});

test('SOAP-02 vulnerable: PreviewTemplate uses the merge-tag renderer (literal text)', function (): void {
    $result = soap_email('vulnerable', 'PreviewTemplate', SOAP_EMAIL_EXPLOIT);
    lacks($result['html'], SOAP_EMAIL_PRODUCT);
    contains($result['html'], SOAP_EMAIL_EXPLOIT);
});

test('SOAP-02 secure: the same payloads stay literal text for both operations', function (): void {
    $token = unit_state();
    $payloads = [SOAP_EMAIL_EXPLOIT, "{{7*7}} {{7*'7'}}", "{{ ['" . token_path() . "']|map('file_get_contents')|join }}", 'Total {{ 7*7 }'];
    foreach (SoapEmailPreview::RENDERERS as $operation) {
        foreach ($payloads as $payload) {
            $result = soap_email('secure', $operation, $payload, $payload);
            lacks($result['html'], SOAP_EMAIL_PRODUCT);
            lacks($result['html'], $token);
            contains($result['html'], '{{', 'payload shown as written');
        }
    }
    contains(soap_email('secure', 'PreviewEmail', SOAP_EMAIL_EXPLOIT)['html'], SOAP_EMAIL_EXPLOIT);
});

test('SOAP-02 input checks: operation, empty body and length', function (): void {
    foreach (['vulnerable', 'secure'] as $mode) {
        same('The preview operation is not supported.', user_error_of(fn () => soap_email($mode, 'RenderEmail', SOAP_EMAIL_LEGIT)));
        same('Enter a message body.', user_error_of(fn () => soap_email($mode, 'PreviewEmail', "  \n")));
        contains(user_error_of(fn () => soap_email($mode, 'PreviewEmail', str_repeat('a', 20001))), 'too long');
    }
});

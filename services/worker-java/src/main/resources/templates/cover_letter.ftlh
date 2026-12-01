<!DOCTYPE html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<title>${title!}</title>
<style>
  @page { size: A4; margin: 22mm 20mm; }
  body { font-family: "Helvetica Neue", Arial, sans-serif; font-size: 10.5pt; color: #1f2933; line-height: 1.5; }
  .letterhead { display: flex; justify-content: space-between; border-bottom: 2px solid #0d9488; padding-bottom: 8px; }
  .letterhead .company { font-size: 14pt; font-weight: 600; color: #0f766e; }
  .letterhead .contact { text-align: right; font-size: 9pt; color: #52606d; }
  .recipient { margin-top: 28px; }
  .date { margin-top: 18px; color: #52606d; }
  .subject { margin-top: 18px; font-weight: 600; }
  .letter-body { margin-top: 14px; white-space: pre-line; }
  .signature { margin-top: 28px; }
  .footer { margin-top: 40px; border-top: 1px solid #cbd2d9; padding-top: 6px; font-size: 8pt; color: #7b8794; }
</style>
</head>
<body>
<div class="letterhead">
  <div class="company">${sender.company!}</div>
  <div class="contact">${sender.full_name!}<br>${sender.title!}<br>${sender.email!}</div>
</div>
<div class="recipient">
  ${customer.name!}<br>
  <#if customer.contact_name?has_content>For the attention of ${customer.contact_name!}<br></#if>
  ${customer.address_line1!}<br>
  ${customer.postcode!} ${customer.city!}<br>
  ${customer.country!}
</div>
<div class="date">${today!}</div>
<div class="subject">${title!}</div>
<div class="letter-body">${body_html?no_esc}</div>
<div class="signature">${sender.full_name!}<br>${sender.title!}, ${sender.company!}</div>
<div class="footer">${sender.company!} · Registered in England and Wales · This document was delivered through the customer portal.</div>
</body>
</html>

<div class="nf-statement nf-statement-account" style="font-family:-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#1f2933;max-width:780px;margin:0 auto;background:#ffffff;border:1px solid #e3e8ee;border-radius:10px;padding:36px 40px;font-size:13px;line-height:1.5">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse">
    <tr>
      <td style="vertical-align:top">
        <div style="font-size:20px;font-weight:700;color:#0f766e">${org.name!}</div>
        <div style="color:#52606d;font-size:12px">${org.legal_name!}<br>${org.address!}<br>${org.support_email!}</div>
      </td>
      <td style="vertical-align:top;text-align:right">
        <div style="font-size:22px;font-weight:700;letter-spacing:0.06em;color:#102a43">STATEMENT</div>
        <div style="font-size:14px;font-weight:600">${customer.account_number!}</div>
        <div style="color:#52606d;font-size:12px">${period.from!} &ndash; ${period.to!}<br>Currency ${currency!}</div>
      </td>
    </tr>
  </table>

  <div style="margin-top:26px">
    <div style="font-size:11px;font-weight:600;color:#829ab1;text-transform:uppercase;letter-spacing:0.06em">Account</div>
    <div style="font-weight:600;margin-top:4px">${customer.name!}</div>
    <div style="color:#52606d">${customer.address_line1!}<br>${customer.postcode!} ${customer.city!}<br>${customer.country!}</div>
    <div style="color:#52606d">${customer.billing_email!}</div>
  </div>

  <#if remark?has_content>
  <div class="statement-remark" style="margin-top:18px;padding:12px 16px;background:#fffbeb;border-left:3px solid #d97706;border-radius:4px;white-space:pre-line"><div style="font-size:11px;font-weight:600;color:#b45309;text-transform:uppercase;letter-spacing:0.06em">Remark</div>${remark}</div>
  </#if>

  <table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;margin-top:24px">
    <thead>
      <tr style="background:#f5f7fa">
        <th style="text-align:left;padding:9px 10px;font-size:11px;color:#52606d;text-transform:uppercase;border-bottom:1px solid #e3e8ee">Invoice</th>
        <th style="text-align:left;padding:9px 10px;font-size:11px;color:#52606d;text-transform:uppercase;border-bottom:1px solid #e3e8ee">Issued</th>
        <th style="text-align:left;padding:9px 10px;font-size:11px;color:#52606d;text-transform:uppercase;border-bottom:1px solid #e3e8ee">Due</th>
        <th style="text-align:left;padding:9px 10px;font-size:11px;color:#52606d;text-transform:uppercase;border-bottom:1px solid #e3e8ee">Status</th>
        <th style="text-align:right;padding:9px 10px;font-size:11px;color:#52606d;text-transform:uppercase;border-bottom:1px solid #e3e8ee">Total</th>
        <th style="text-align:right;padding:9px 10px;font-size:11px;color:#52606d;text-transform:uppercase;border-bottom:1px solid #e3e8ee">Paid</th>
        <th style="text-align:right;padding:9px 10px;font-size:11px;color:#52606d;text-transform:uppercase;border-bottom:1px solid #e3e8ee">Balance</th>
      </tr>
    </thead>
    <tbody>
      <#list invoices as inv>
      <tr>
        <td style="padding:8px 10px;border-bottom:1px solid #f0f4f8">${inv.number!}</td>
        <td style="padding:8px 10px;border-bottom:1px solid #f0f4f8">${inv.issue_date!}</td>
        <td style="padding:8px 10px;border-bottom:1px solid #f0f4f8">${inv.due_date!}</td>
        <td style="padding:8px 10px;border-bottom:1px solid #f0f4f8">${inv.status!}</td>
        <td style="padding:8px 10px;border-bottom:1px solid #f0f4f8;text-align:right">${inv.total!}</td>
        <td style="padding:8px 10px;border-bottom:1px solid #f0f4f8;text-align:right">${inv.paid!}</td>
        <td style="padding:8px 10px;border-bottom:1px solid #f0f4f8;text-align:right">${inv.balance!}</td>
      </tr>
      <#else>
      <tr><td colspan="7" style="padding:12px 10px;color:#829ab1">No invoices in this period.</td></tr>
      </#list>
    </tbody>
  </table>

  <table role="presentation" cellpadding="0" cellspacing="0" style="border-collapse:collapse;margin:18px 0 0 auto;min-width:280px">
    <tr><td style="padding:4px 10px;color:#52606d">Invoiced</td><td style="padding:4px 10px;text-align:right">${totals.invoiced!}</td></tr>
    <tr><td style="padding:4px 10px;color:#52606d">Paid</td><td style="padding:4px 10px;text-align:right">${totals.paid!}</td></tr>
    <tr><td style="padding:8px 10px;font-weight:700;border-top:2px solid #102a43">Balance due</td><td style="padding:8px 10px;text-align:right;font-weight:700;border-top:2px solid #102a43">${totals.balance!} ${currency!}</td></tr>
  </table>


  <div style="margin-top:32px;padding-top:14px;border-top:1px solid #e3e8ee;color:#829ab1;font-size:11px;text-align:center">
    ${org.legal_name!}<#if org.vat_number?has_content> &middot; VAT ${org.vat_number}</#if> &middot; ${org.support_email!}
  </div>
</div>

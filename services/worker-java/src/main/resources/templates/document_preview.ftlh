<div class="nf-document" style="font-family:-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#1f2933;max-width:760px;margin:0 auto;background:#ffffff;border:1px solid #e3e8ee;border-radius:10px;padding:36px 44px;font-size:14px;line-height:1.6">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse">
    <tr>
      <td style="vertical-align:top">
        <div style="font-size:18px;font-weight:700;color:#0f766e">${org.name!}</div>
        <div style="color:#52606d;font-size:12px">${org.legal_name!}<br>${org.address!}</div>
      </td>
      <td style="vertical-align:top;text-align:right">
        <div style="font-size:12px;font-weight:700;letter-spacing:0.08em;color:#102a43">CUSTOMER DOCUMENT</div>
        <div style="font-size:13px;font-weight:600">${document.id!}</div>
        <div style="color:#52606d;font-size:12px"><#if document.status?has_content>${document.status} &middot; </#if>${today!}</div>
      </td>
    </tr>
  </table>
  <div class="nf-document-recipient" style="margin-top:28px;font-size:13px">
    ${customer.name!}<#if customer.account_number?has_content> <span style="color:#52606d">(${customer.account_number})</span></#if><br>
    <#if customer.contact_name?has_content>For the attention of ${customer.contact_name}<br></#if>
    ${customer.address_line1!}<br>
    ${customer.city!} ${customer.postcode!}<br>
    ${customer.country!}
  </div>
  <div class="nf-document-date" style="margin-top:18px;color:#52606d;font-size:13px">${today!}</div>
  <h1 style="font-size:19px;font-weight:700;margin:18px 0 10px;color:#102a43">${document.title!}</h1>
  <div class="nf-document-body" style="font-size:14px">
${document.body_html?no_esc}
  </div>
  <div class="nf-document-signature" style="margin-top:28px;font-size:13px">${sender.full_name!}<br><span style="color:#52606d">${sender.title!}<#if sender.company?has_content>, ${sender.company}</#if><br>${sender.email!}</span></div>
  <div class="nf-document-footer" style="margin-top:36px;padding-top:10px;border-top:1px solid #e3e8ee;color:#7b8794;font-size:11px">${org.legal_name!} &middot; ${org.address!}</div>
</div>

<div class="nf-clause" style="font-family:Georgia,'Times New Roman',serif;color:#1f2933;max-width:720px;margin:0 auto;background:#ffffff;border:1px solid #e3e8ee;border-radius:10px;padding:36px 44px;font-size:14px;line-height:1.6">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;font-family:-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif">
    <tr>
      <td style="vertical-align:top">
        <div style="font-size:18px;font-weight:700;color:#0f766e">${org.name!}</div>
        <div style="color:#52606d;font-size:12px">${org.legal_name!}<br>${org.address!}</div>
      </td>
      <td style="vertical-align:top;text-align:right">
        <div style="font-size:12px;font-weight:700;letter-spacing:0.08em;color:#102a43">CONTRACT CLAUSE</div>
        <div style="font-size:13px;font-weight:600">${contract.number!}</div>
        <div style="color:#52606d;font-size:12px">Starts ${contract.start_date!} &middot; ${contract.term_months!} months</div>
      </td>
    </tr>
  </table>
  <p class="nf-clause-parties" style="margin-top:24px;color:#52606d;font-size:13px">Between ${org.legal_name!} and ${customer.name!} (${customer.account_number!}), ${customer.address_line1!}, ${customer.city!} ${customer.postcode!}.</p>
  <h2 style="font-size:17px;margin:22px 0 8px">${clause.number}. ${clause.title}</h2>
<!--clause-body-->
  <div class="nf-clause-signature" style="margin-top:30px;padding-top:12px;border-top:1px solid #e3e8ee;color:#52606d;font-size:12px;font-family:-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif">Prepared by ${signatory} &middot; ${generated_on!} &middot; Draft for review, not signed</div>
</div>

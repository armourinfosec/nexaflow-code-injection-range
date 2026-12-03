/*!
 * NexaFlow API client 2.6.0
 * A small client for the NexaFlow REST API (v2), for browsers and Node.js 18+ (uses fetch).
 *
 *   const client = new NexaFlowClient({ baseUrl: "https://nexaflow.example", apiKey: "nfk_..." });
 *   const me = await client.me();
 *
 * Errors are thrown as NexaFlowApiError with the HTTP status and the API's error code and message.
 */
(function (root, factory) {
  "use strict";
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.NexaFlowClient = factory();
  }
}(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  class NexaFlowApiError extends Error {
    constructor(status, code, message, field) {
      super(message);
      this.name = "NexaFlowApiError";
      this.status = status;
      this.code = code;
      this.field = field;
    }
  }

  class NexaFlowClient {
    constructor(options) {
      const opts = options || {};
      this.baseUrl = (opts.baseUrl || "").replace(/\/+$/, "");
      this.apiKey = opts.apiKey || "";
      this.version = opts.version || "v2";
    }

    url(path, query) {
      const search = new URLSearchParams();
      Object.entries(query || {}).forEach(([k, v]) => {
        if (v !== undefined && v !== null && v !== "") search.append(k, Array.isArray(v) ? v.join(",") : String(v));
      });
      const qs = search.toString();
      return `${this.baseUrl}/api/${this.version}${path}${qs ? `?${qs}` : ""}`;
    }

    async request(method, path, { query, body } = {}) {
      const headers = { "X-API-Key": this.apiKey, Accept: "application/json" };
      let verb = method;
      // The API gateway only lets GET and POST through: other methods travel as POST with an override header.
      if (!["GET", "POST"].includes(method)) {
        headers["X-HTTP-Method-Override"] = method;
        verb = "POST";
      }
      if (body !== undefined) headers["Content-Type"] = "application/json";
      const res = await fetch(this.url(path, query), {
        method: verb, headers, body: body === undefined ? undefined : JSON.stringify(body),
      });
      const data = res.status === 204 ? null : await res.json().catch(() => null);
      if (!res.ok) {
        const err = (data && data.error) || {};
        throw new NexaFlowApiError(res.status, err.code || "http_error", err.message || res.statusText, err.field);
      }
      return data;
    }

    // ------------------------------------------------------------------ account and customers
    me() { return this.request("GET", "/me"); }

    customers({ limit, offset } = {}) { return this.request("GET", "/customers", { query: { limit, offset } }); }

    statement(account) { return this.request("GET", `/customers/${encodeURIComponent(account)}/statement`); }

    // ------------------------------------------------------------------ sales
    products() { return this.request("GET", "/products"); }

    /** lines: [{ sku, quantity }], notes: [{ audience: "customer" | "internal", text }] */
    previewQuote({ customer, lines, notes, validDays } = {}) {
      return this.request("POST", "/quotes/preview", { body: { customer, lines, notes, valid_days: validDays } });
    }

    // ------------------------------------------------------------------ messages
    messageTemplates() { return this.request("GET", "/messages/templates"); }

    previewMessage({ template, subject, body, customer } = {}) {
      return this.request("POST", "/messages/preview", { body: { template, subject, body, customer } });
    }

    // ------------------------------------------------------------------ reports
    reports() { return this.request("GET", "/reports"); }

    /** fields: e.g. ["id", "name", "header_html"] */
    renderReport(reportId, { header, period, fields } = {}) {
      return this.request("POST", `/reports/${encodeURIComponent(reportId)}/render`, {
        query: { fields }, body: { header, period },
      });
    }

    // ------------------------------------------------------------------ workflows
    checkNotification({ subject, body, request, workflow } = {}) {
      return this.request("POST", "/notifications/check", { body: { subject, body, request, workflow } });
    }

    /** requests: [{ id, method, path, body }] (at most 50) */
    batch(requests) { return this.request("POST", "/batch", { body: { requests } }); }

    // Used by the workflow designer's rule editor (internal: not part of the public API and may change).
    evaluateRule({ condition, request } = {}) {
      return this.request("POST", "/internal/rules/evaluate", { body: { condition, request } });
    }

    // ------------------------------------------------------------------ finance
    ledger({ limit, cursor } = {}) { return this.request("GET", "/ledger", { query: { limit, cursor } }); }

    async *ledgerPages({ limit } = {}) {
      let cursor;
      do {
        const page = await this.ledger({ limit, cursor });
        yield page;
        cursor = page.next_cursor;
      } while (cursor);
    }

    payments({ limit } = {}) { return this.request("GET", "/payments", { query: { limit } }); }

    receipt(paymentId) { return this.request("GET", `/receipts/${encodeURIComponent(paymentId)}`); }

    previewReceiptDraft(paymentId, template) {
      return this.request("PATCH", `/receipts/${encodeURIComponent(paymentId)}`, { body: { template } });
    }

    // ------------------------------------------------------------------ webhooks
    webhooks() { return this.request("GET", "/webhooks"); }

    /** transform: "standard" | "flat" | "minimal" | "slack" */
    testWebhook(name, { event, transform } = {}) {
      return this.request("POST", `/webhooks/${encodeURIComponent(name)}/test`, { body: { event, transform } });
    }
  }

  NexaFlowClient.NexaFlowApiError = NexaFlowApiError;
  return NexaFlowClient;
}));

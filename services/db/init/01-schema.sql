-- NexaFlow schema (PostgreSQL 16). Objects are owned by the application role.
-- Every foreign key is DEFERRABLE so fixture restores can replace rows inside one transaction.
SET ROLE nexaflow_app;

CREATE TABLE organizations (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name            text        NOT NULL,
    legal_name      text        NOT NULL,
    country         char(2)     NOT NULL,
    base_currency   char(3)     NOT NULL,
    timezone        text        NOT NULL,
    support_email   text        NOT NULL,
    logo_text       text        NOT NULL,
    address         text,
    vat_number      text,
    website         text,
    company_number  text
);

CREATE TABLE users (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    org_id          bigint      NOT NULL REFERENCES organizations (id) DEFERRABLE INITIALLY IMMEDIATE,
    username        text        NOT NULL UNIQUE,
    email           text        NOT NULL UNIQUE,
    full_name       text        NOT NULL,
    title           text,
    department      text,
    role            text        NOT NULL CHECK (role IN ('admin', 'finance', 'operations', 'designer',
                                                         'marketing', 'support', 'analyst', 'requester')),
    password_hash   text        NOT NULL,
    status          text        NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'invited', 'suspended')),
    phone           text,
    last_login_at   timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE role_permissions (
    role            text NOT NULL,
    permission      text NOT NULL,
    PRIMARY KEY (role, permission)
);

CREATE TABLE customers (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    account_number      text          NOT NULL UNIQUE,
    name                text          NOT NULL,
    industry            text          NOT NULL,
    segment             text          NOT NULL CHECK (segment IN ('Standard', 'Silver', 'Gold', 'Strategic')),
    region              text          NOT NULL,
    billing_email       text          NOT NULL,
    phone               text,
    address_line1       text          NOT NULL,
    city                text          NOT NULL,
    postcode            text          NOT NULL,
    country             char(2)       NOT NULL DEFAULT 'GB',
    payment_terms_days  integer       NOT NULL DEFAULT 30,
    credit_limit        numeric(12,2) NOT NULL DEFAULT 0,
    account_manager_id  bigint        REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    status              text          NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'on_hold', 'closed')),
    customer_since      date          NOT NULL,
    created_at          timestamptz   NOT NULL DEFAULT now()
);

CREATE TABLE contacts (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id     bigint  NOT NULL REFERENCES customers (id) DEFERRABLE INITIALLY IMMEDIATE,
    full_name       text    NOT NULL,
    email           text    NOT NULL,
    phone           text,
    job_title       text,
    is_primary      boolean NOT NULL DEFAULT false
);

CREATE TABLE products (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sku             text          NOT NULL UNIQUE,
    name            text          NOT NULL,
    unit            text          NOT NULL,
    unit_price      numeric(12,2) NOT NULL,
    tax_rate        numeric(5,2)  NOT NULL DEFAULT 20,
    active          boolean       NOT NULL DEFAULT true
);

CREATE TABLE invoices (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    invoice_number  text          NOT NULL UNIQUE,
    customer_id     bigint        NOT NULL REFERENCES customers (id) DEFERRABLE INITIALLY IMMEDIATE,
    issue_date      date          NOT NULL,
    due_date        date          NOT NULL,
    currency        char(3)       NOT NULL DEFAULT 'GBP',
    status          text          NOT NULL CHECK (status IN ('draft', 'sent', 'paid', 'overdue', 'void')),
    subtotal        numeric(12,2) NOT NULL DEFAULT 0,
    tax_total       numeric(12,2) NOT NULL DEFAULT 0,
    discount_total  numeric(12,2) NOT NULL DEFAULT 0,
    total           numeric(12,2) NOT NULL DEFAULT 0,
    customer_note   text          NOT NULL DEFAULT '',
    terms           text          NOT NULL DEFAULT '',
    po_reference    text,
    created_by      bigint        REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    created_at      timestamptz   NOT NULL DEFAULT now(),
    updated_at      timestamptz   NOT NULL DEFAULT now()
);

CREATE TABLE invoice_lines (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    invoice_id      bigint        NOT NULL REFERENCES invoices (id) DEFERRABLE INITIALLY IMMEDIATE,
    product_id      bigint        REFERENCES products (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    description     text          NOT NULL,
    quantity        numeric(12,2) NOT NULL,
    unit_price      numeric(12,2) NOT NULL,
    tax_rate        numeric(5,2)  NOT NULL,
    line_total      numeric(12,2) NOT NULL,
    position        integer       NOT NULL
);

CREATE TABLE payments (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    invoice_id      bigint        NOT NULL REFERENCES invoices (id) DEFERRABLE INITIALLY IMMEDIATE,
    amount          numeric(12,2) NOT NULL CHECK (amount > 0),
    paid_at         timestamptz   NOT NULL,
    method          text          NOT NULL CHECK (method IN ('BACS', 'Card', 'Direct Debit', 'Cheque', 'CHAPS')),
    reference       text,
    recorded_by     bigint        REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE
);

CREATE TABLE email_templates (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    key             text        NOT NULL UNIQUE,
    name            text        NOT NULL,
    category        text        NOT NULL CHECK (category IN ('transactional', 'notification')),
    subject         text        NOT NULL,
    body            text        NOT NULL,
    locale          text        NOT NULL DEFAULT 'en-GB',
    is_system       boolean     NOT NULL DEFAULT false,
    updated_by      bigint      REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE campaigns (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name              text        NOT NULL,
    audience_segment  text        NOT NULL,
    status            text        NOT NULL CHECK (status IN ('draft', 'scheduled', 'sent')),
    subject           text        NOT NULL,
    body              text        NOT NULL,
    scheduled_for     timestamptz,
    updated_by        bigint      REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    updated_at        timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE document_layouts (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    key             text        NOT NULL UNIQUE,
    name            text        NOT NULL,
    document_type   text        NOT NULL CHECK (document_type IN ('msa', 'sow', 'nda', 'cover_letter', 'statement', 'renewal')),
    source          text        NOT NULL,
    version         integer     NOT NULL DEFAULT 1,
    status          text        NOT NULL CHECK (status IN ('draft', 'published', 'retired')),
    updated_by      bigint      REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE customer_documents (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id     bigint      NOT NULL REFERENCES customers (id) DEFERRABLE INITIALLY IMMEDIATE,
    layout_id       bigint      REFERENCES document_layouts (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    title           text        NOT NULL,
    body            text        NOT NULL,
    status          text        NOT NULL CHECK (status IN ('draft', 'ready', 'delivered')),
    created_by      bigint      REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE document_exports (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id     bigint      NOT NULL REFERENCES customer_documents (id) DEFERRABLE INITIALLY IMMEDIATE,
    requested_by    bigint      REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    format          text        NOT NULL DEFAULT 'PDF',
    status          text        NOT NULL CHECK (status IN ('queued', 'rendering', 'delivered', 'failed')),
    queued_at       timestamptz NOT NULL DEFAULT now(),
    started_at      timestamptz,
    completed_at    timestamptz,
    size_bytes      integer,
    page_count      integer,
    error           text
);

CREATE TABLE report_layouts (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name            text        NOT NULL,
    header_template text        NOT NULL,
    footer_template text        NOT NULL,
    updated_by      bigint      REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE report_definitions (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name            text        NOT NULL,
    description     text        NOT NULL DEFAULT '',
    dataset         text        NOT NULL CHECK (dataset IN ('invoices', 'customers', 'approvals', 'tickets')),
    filters         jsonb       NOT NULL DEFAULT '{}'::jsonb,
    columns         jsonb       NOT NULL DEFAULT '[]'::jsonb,
    layout_id       bigint      REFERENCES report_layouts (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    owner_id        bigint      REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    schedule        text,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE report_runs (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    report_id       bigint      REFERENCES report_definitions (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    report_name     text        NOT NULL,
    run_by          bigint      REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    started_at      timestamptz NOT NULL DEFAULT now(),
    finished_at     timestamptz,
    row_count       integer     NOT NULL DEFAULT 0,
    status          text        NOT NULL CHECK (status IN ('completed', 'failed'))
);

CREATE TABLE workflows (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    key             text        NOT NULL UNIQUE,
    name            text        NOT NULL,
    description     text        NOT NULL,
    trigger_event   text        NOT NULL,
    status          text        NOT NULL CHECK (status IN ('active', 'draft', 'paused')),
    owner_id        bigint      REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    version         integer     NOT NULL DEFAULT 1,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE workflow_steps (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    workflow_id     bigint      NOT NULL REFERENCES workflows (id) DEFERRABLE INITIALLY IMMEDIATE,
    position        integer     NOT NULL,
    name            text        NOT NULL,
    step_type       text        NOT NULL CHECK (step_type IN ('approval', 'notification', 'condition', 'automation')),
    approver_role   text,
    sla_hours       integer,
    config          jsonb       NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE notification_templates (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    workflow_id     bigint      NOT NULL REFERENCES workflows (id) DEFERRABLE INITIALLY IMMEDIATE,
    step_id         bigint      REFERENCES workflow_steps (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    name            text        NOT NULL,
    channel         text        NOT NULL DEFAULT 'email' CHECK (channel IN ('email', 'teams')),
    subject         text        NOT NULL,
    body            text        NOT NULL,
    recipients      jsonb       NOT NULL DEFAULT '[]'::jsonb,
    updated_by      bigint      REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE notification_deliveries (
    id                        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    notification_template_id  bigint      NOT NULL REFERENCES notification_templates (id) DEFERRABLE INITIALLY IMMEDIATE,
    triggered_by              bigint      REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    kind                      text        NOT NULL CHECK (kind IN ('test', 'live')),
    status                    text        NOT NULL CHECK (status IN ('sent', 'skipped', 'failed')),
    recipient_count           integer     NOT NULL DEFAULT 0,
    created_at                timestamptz NOT NULL DEFAULT now(),
    detail                    text
);

CREATE TABLE approval_rules (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    workflow_id     bigint      NOT NULL REFERENCES workflows (id) DEFERRABLE INITIALLY IMMEDIATE,
    name            text        NOT NULL,
    condition       text        NOT NULL,
    route_to_role   text        NOT NULL,
    priority        integer     NOT NULL DEFAULT 100,
    enabled         boolean     NOT NULL DEFAULT true,
    updated_by      bigint      REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE purchase_requests (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    request_number  text          NOT NULL UNIQUE,
    requester_id    bigint        REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    department      text          NOT NULL,
    cost_center     text          NOT NULL,
    category        text          NOT NULL,
    vendor          text,
    amount          numeric(12,2) NOT NULL,
    currency        char(3)       NOT NULL DEFAULT 'GBP',
    description     text          NOT NULL,
    status          text          NOT NULL CHECK (status IN ('pending', 'approved', 'rejected', 'withdrawn')),
    routed_to       text,
    current_step_id bigint        REFERENCES workflow_steps (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    created_at      timestamptz   NOT NULL DEFAULT now(),
    decided_at      timestamptz
);

CREATE TABLE approval_actions (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    request_id      bigint      NOT NULL REFERENCES purchase_requests (id) DEFERRABLE INITIALLY IMMEDIATE,
    step_id         bigint      REFERENCES workflow_steps (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    actor_id        bigint      REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    decision        text        NOT NULL CHECK (decision IN ('submitted', 'routed', 'approved', 'rejected', 'commented')),
    comment         text,
    acted_at        timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE intake_forms (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    key             text        NOT NULL UNIQUE,
    name            text        NOT NULL,
    workflow_id     bigint      REFERENCES workflows (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    description     text        NOT NULL,
    active          boolean     NOT NULL DEFAULT true
);

CREATE TABLE form_fields (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    form_id         bigint      NOT NULL REFERENCES intake_forms (id) DEFERRABLE INITIALLY IMMEDIATE,
    name            text        NOT NULL,
    label           text        NOT NULL,
    field_type      text        NOT NULL CHECK (field_type IN ('text', 'number', 'email', 'textarea', 'select', 'date')),
    required        boolean     NOT NULL DEFAULT false,
    validation_rule text        NOT NULL DEFAULT '',
    error_message   text        NOT NULL DEFAULT '',
    help_text       text        NOT NULL DEFAULT '',
    options         jsonb       NOT NULL DEFAULT '[]'::jsonb,
    position        integer     NOT NULL
);

CREATE TABLE pricing_rules (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name            text        NOT NULL,
    scope           text        NOT NULL CHECK (scope IN ('segment', 'region', 'product', 'all')),
    scope_value     text,
    formula         text        NOT NULL,
    priority        integer     NOT NULL DEFAULT 100,
    enabled         boolean     NOT NULL DEFAULT true,
    valid_from      date,
    valid_to        date,
    updated_by      bigint      REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE automations (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name            text        NOT NULL,
    description     text        NOT NULL DEFAULT '',
    trigger_event   text        NOT NULL CHECK (trigger_event IN ('invoice.paid', 'invoice.overdue', 'ticket.created', 'purchase_request.approved')),
    script          text        NOT NULL,
    status          text        NOT NULL CHECK (status IN ('draft', 'pending_approval', 'active', 'paused')),
    created_by      bigint      REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    approved_by     bigint      REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    approved_at     timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE automation_runs (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    automation_id   bigint      NOT NULL REFERENCES automations (id) DEFERRABLE INITIALLY IMMEDIATE,
    trigger_event   text        NOT NULL,
    trigger_ref     text        NOT NULL,
    payload         jsonb       NOT NULL DEFAULT '{}'::jsonb,
    status          text        NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    queued_at       timestamptz NOT NULL DEFAULT now(),
    started_at      timestamptz,
    finished_at     timestamptz,
    duration_ms     integer,
    log             text        NOT NULL DEFAULT ''
);

CREATE TABLE support_tickets (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ticket_number   text        NOT NULL UNIQUE,
    customer_id     bigint      NOT NULL REFERENCES customers (id) DEFERRABLE INITIALLY IMMEDIATE,
    contact_id      bigint      REFERENCES contacts (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    subject         text        NOT NULL,
    status          text        NOT NULL CHECK (status IN ('open', 'pending', 'resolved', 'closed')),
    priority        text        NOT NULL CHECK (priority IN ('Low', 'Normal', 'High', 'Urgent')),
    channel         text        NOT NULL DEFAULT 'email',
    assignee_id     bigint      REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    first_response_at timestamptz,
    resolved_at     timestamptz
);

CREATE TABLE ticket_messages (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ticket_id       bigint      NOT NULL REFERENCES support_tickets (id) DEFERRABLE INITIALLY IMMEDIATE,
    author_type     text        NOT NULL CHECK (author_type IN ('customer', 'agent', 'system')),
    author_id       bigint      REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    author_name     text        NOT NULL,
    body            text        NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE support_macros (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name            text        NOT NULL,
    category        text        NOT NULL,
    body            text        NOT NULL,
    shared          boolean     NOT NULL DEFAULT true,
    created_by      bigint      REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE audit_log (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    occurred_at     timestamptz NOT NULL DEFAULT now(),
    actor_id        bigint      REFERENCES users (id) ON DELETE SET NULL DEFERRABLE INITIALLY IMMEDIATE,
    actor_name      text        NOT NULL,
    action          text        NOT NULL,
    entity_type     text        NOT NULL,
    entity_id       text,
    ip              text,
    detail          jsonb       NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE settings (
    key             text PRIMARY KEY,
    value           jsonb NOT NULL
);

-- ------------------------------------------------------------------ indexes
CREATE INDEX ON users (role);
CREATE INDEX ON customers (account_manager_id);
CREATE INDEX ON customers (segment);
CREATE INDEX ON contacts (customer_id);
CREATE INDEX ON invoices (customer_id);
CREATE INDEX ON invoices (status);
CREATE INDEX ON invoices (issue_date);
CREATE INDEX ON invoices (due_date);
CREATE INDEX ON invoice_lines (invoice_id);
CREATE INDEX ON payments (invoice_id);
CREATE INDEX ON payments (paid_at);
CREATE INDEX ON customer_documents (customer_id);
CREATE INDEX ON customer_documents (layout_id);
CREATE INDEX ON document_exports (document_id);
CREATE INDEX ON document_exports (status);
CREATE INDEX ON report_definitions (layout_id);
CREATE INDEX ON report_runs (report_id);
CREATE INDEX ON workflow_steps (workflow_id);
CREATE INDEX ON notification_templates (workflow_id);
CREATE INDEX ON notification_deliveries (notification_template_id);
CREATE INDEX ON approval_rules (workflow_id);
CREATE INDEX ON purchase_requests (status);
CREATE INDEX ON purchase_requests (requester_id);
CREATE INDEX ON approval_actions (request_id);
CREATE INDEX ON form_fields (form_id);
CREATE INDEX ON automation_runs (automation_id);
CREATE INDEX ON automation_runs (status);
CREATE INDEX ON support_tickets (customer_id);
CREATE INDEX ON support_tickets (status);
CREATE INDEX ON ticket_messages (ticket_id);
CREATE INDEX ON audit_log (occurred_at);
CREATE INDEX ON audit_log (entity_type, entity_id);

-- ------------------------------------------------------------------ reporting views
CREATE VIEW v_invoice_balances AS
SELECT i.id, i.invoice_number, i.customer_id, i.issue_date, i.due_date, i.status, i.currency, i.total,
       COALESCE(p.paid, 0)::numeric(12,2)                         AS paid,
       (i.total - COALESCE(p.paid, 0))::numeric(12,2)             AS balance,
       GREATEST(CURRENT_DATE - i.due_date, 0)                     AS days_overdue
FROM invoices i
LEFT JOIN (SELECT invoice_id, SUM(amount) AS paid FROM payments GROUP BY invoice_id) p ON p.invoice_id = i.id;

CREATE VIEW v_ar_aging AS
SELECT c.id AS customer_id, c.name, c.account_number,
       COALESCE(SUM(b.balance) FILTER (WHERE b.days_overdue = 0), 0)::numeric(12,2)                     AS current_amount,
       COALESCE(SUM(b.balance) FILTER (WHERE b.days_overdue BETWEEN 1 AND 30), 0)::numeric(12,2)       AS days_1_30,
       COALESCE(SUM(b.balance) FILTER (WHERE b.days_overdue BETWEEN 31 AND 60), 0)::numeric(12,2)      AS days_31_60,
       COALESCE(SUM(b.balance) FILTER (WHERE b.days_overdue BETWEEN 61 AND 90), 0)::numeric(12,2)      AS days_61_90,
       COALESCE(SUM(b.balance) FILTER (WHERE b.days_overdue > 90), 0)::numeric(12,2)                   AS days_90_plus,
       COALESCE(SUM(b.balance), 0)::numeric(12,2)                                                      AS total_outstanding
FROM customers c
LEFT JOIN v_invoice_balances b ON b.customer_id = c.id AND b.status IN ('sent', 'overdue') AND b.balance > 0
GROUP BY c.id, c.name, c.account_number;

CREATE VIEW v_monthly_revenue AS
SELECT date_trunc('month', i.issue_date)::date AS month,
       COUNT(*)                                 AS invoice_count,
       SUM(i.subtotal)::numeric(12,2)           AS net_amount,
       SUM(i.total)::numeric(12,2)              AS gross_amount
FROM invoices i
WHERE i.status <> 'void' AND i.status <> 'draft'
GROUP BY 1;

CREATE VIEW v_approval_cycle_times AS
SELECT r.department,
       COUNT(*)                                                                   AS decided,
       ROUND(AVG(EXTRACT(EPOCH FROM (r.decided_at - r.created_at)) / 3600.0)::numeric, 1) AS avg_hours,
       COUNT(*) FILTER (WHERE r.status = 'approved')                              AS approved,
       COUNT(*) FILTER (WHERE r.status = 'rejected')                              AS rejected
FROM purchase_requests r
WHERE r.decided_at IS NOT NULL
GROUP BY r.department;

RESET ROLE;

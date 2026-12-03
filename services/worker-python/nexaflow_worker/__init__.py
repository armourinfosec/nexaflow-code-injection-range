"""NexaFlow rendering and rules worker (Python).

A worker holds exactly one lab module (``LAB_MODULE``). The supervisor (HTTP server, control API and
state) never evaluates user input itself: every template render or rule evaluation runs in a freshly
forked executor process with resource limits and a wall-clock budget (see ``executor.py``).
"""

LAB_MODULES = (
    "invoice_note",
    "report_layout",
    "workflow_notification",
    "support_macro",
    "pricing_rule",
    "api_quote_notes",
    "api_report_fields",
    "api_batch_notify",
    "api_receipt_template",
    "api_soap_letter",
    "api_soap_validate",
    "api_soap_report",
    "api_soap_rating",
    "api_gql_title",
    "api_gql_deliverable",
    "api_gql_layout",
    "api_vh_dry_run",
    "api_ins_partner_pricing",
    "api_ins_signed_exports",
    "api_vh_cover_note",
    "api_vh_footer",
    "api_vh_rating",
    "api_ins_rate_cards",
    "api_vh_deliverability",
    "api_vh_themes",
    "api_ins_helpdesk",
)

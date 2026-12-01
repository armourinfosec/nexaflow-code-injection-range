"""Customer documents and the export queue (documents are delivered to the customer portal)."""
from __future__ import annotations

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .. import audit, db
from ..auth import can, permission_required
from ._util import form_text, get_or_404, paginate

bp = Blueprint("documents", __name__, url_prefix="/documents")
MERGE_FIELDS = ["${customer.name}", "${customer.contact_name}", "${customer.city}", "${sender.full_name}",
                "${sender.title}", "${sender.company}", "${today}"]


@bp.get("")
@permission_required("documents.view")
def index():
    q = (request.args.get("q") or "").strip()
    where, params = "TRUE", []
    if q:
        where = "(d.title ILIKE %s OR c.name ILIKE %s)"
        params = [f"%{q}%", f"%{q}%"]
    rows, page, pages, total = paginate(
        f"SELECT COUNT(*) FROM customer_documents d JOIN customers c ON c.id = d.customer_id WHERE {where}",
        f"SELECT d.*, c.name AS customer, l.name AS layout, (SELECT MAX(completed_at) FROM document_exports e "
        f"WHERE e.document_id = d.id AND e.status = 'delivered') AS last_delivered FROM customer_documents d "
        f"JOIN customers c ON c.id = d.customer_id LEFT JOIN document_layouts l ON l.id = d.layout_id WHERE {where} "
        f"ORDER BY d.updated_at DESC", params)
    return render_template("documents/list.html", rows=rows, page=page, pages=pages, total=total, q=q)


def _load(document_id: int) -> dict:
    return get_or_404("SELECT d.*, c.name AS customer, l.name AS layout FROM customer_documents d JOIN customers c "
                      "ON c.id = d.customer_id LEFT JOIN document_layouts l ON l.id = d.layout_id WHERE d.id = %s",
                      (document_id,))


@bp.get("/<int:document_id>")
@permission_required("documents.view")
def detail(document_id: int):
    doc = _load(document_id)
    exports = db.query("SELECT e.*, u.full_name AS requested_by_name FROM document_exports e LEFT JOIN users u ON "
                       "u.id = e.requested_by WHERE e.document_id = %s ORDER BY e.queued_at DESC", (document_id,))
    layouts = db.query("SELECT id, name FROM document_layouts WHERE status <> 'retired' ORDER BY name")
    return render_template("documents/detail.html", doc=doc, exports=exports, layouts=layouts, merge_fields=MERGE_FIELDS)


def _save(doc: dict) -> None:
    title = (request.form.get("title") or doc["title"]).strip()[:160] or doc["title"]
    body = form_text("body", 20000)
    layout_id = request.form.get("layout_id")
    layout_id = int(layout_id) if layout_id and layout_id.isdigit() else doc["layout_id"]
    db.execute("UPDATE customer_documents SET title = %s, body = %s, layout_id = %s, updated_at = now(), "
               "status = CASE WHEN status = 'draft' THEN 'ready' ELSE status END WHERE id = %s",
               (title, body, layout_id, doc["id"]))
    audit.record("document.updated", "document", doc["id"])


@bp.post("/<int:document_id>")
@permission_required("documents.edit")
def save(document_id: int):
    _save(_load(document_id))
    flash("Document saved.", "success")
    return redirect(url_for("documents.detail", document_id=document_id))


@bp.post("/<int:document_id>/export")
@permission_required("documents.edit")
def export(document_id: int):
    doc = _load(document_id)
    if "body" in request.form:
        _save(doc)
    pending = db.scalar("SELECT COUNT(*) FROM document_exports WHERE document_id = %s AND status IN ('queued','rendering')",
                        (document_id,))
    if pending:
        flash("An export of this document is already in progress.", "warning")
        return redirect(url_for("documents.detail", document_id=document_id))
    row = db.execute("INSERT INTO document_exports (document_id, requested_by, format, status) VALUES (%s, %s, 'PDF', "
                     "'queued') RETURNING id", (document_id, g.user["id"]), returning=True)
    audit.record("document.export_requested", "document", document_id, {"export_id": row["id"]})
    flash("Export queued. The PDF will be delivered to the customer portal when it is ready.", "success")
    return redirect(url_for("documents.detail", document_id=document_id))


@bp.get("/exports")
@permission_required("documents.view")
def exports():
    rows, page, pages, total = paginate(
        "SELECT COUNT(*) FROM document_exports",
        "SELECT e.*, d.title, c.name AS customer, u.full_name AS requested_by_name FROM document_exports e "
        "JOIN customer_documents d ON d.id = e.document_id JOIN customers c ON c.id = d.customer_id "
        "LEFT JOIN users u ON u.id = e.requested_by ORDER BY e.queued_at DESC, e.id DESC")
    return render_template("documents/exports.html", rows=rows, page=page, pages=pages, total=total,
                           can_edit=can("documents.edit"))

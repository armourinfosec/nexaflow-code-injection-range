"""Report previews for the report viewer's GraphQL API (api-gql-report-title).

The report viewer asks the GraphQL API for `reportPreview`: a saved report printed as a page, with the
organisation's name, the report's period, row count, owner and description, and the first rows of the report as
a table. Clients from before 4.0 still send the deprecated `titleTemplate` argument, which NexaFlow passes on
as `title` and which sets the printed report title; a title can use
report fields such as {{ report.period }} ("Revenue for {{ report.period }}"). Without a title the page shows the
report's name.
"""
from __future__ import annotations

from pathlib import Path

import jinja2
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from ..errors import UserError
from .common import GENERIC_TEMPLATE_ERROR, dict_param, template_error, text_param

LAB_ID = "api-gql-report-title"
OPERATIONS = {"api.gql.title": ("vulnerable_render", "secure_render", 5)}

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
LAYOUT_FILE = "report_preview.html"
TITLE_SLOT = "{{ title }}"
DEFAULT_TITLE = "{{ report.name }}"
TITLE_LIMIT = 1_000
COLUMN_LIMIT = 12
COLUMN_WIDTH = 60
ROW_LIMIT = 25

REPORT_FIELDS = ("id", "name", "description", "dataset", "period", "owner", "generated_at", "row_count")
ORG_FIELDS = ("name", "legal_name", "website")


def _text(value) -> str:
    return "" if value is None else str(value)


def _pick(raw: dict, fields: tuple) -> dict:
    return {k: _text(raw.get(k)) for k in fields}


def _list(params: dict, key: str) -> list:
    value = params.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise UserError("The request contains an invalid value.")
    return value


def _table(params: dict) -> tuple[list, list]:
    columns = [_text(column)[:COLUMN_WIDTH] for column in _list(params, "columns")[:COLUMN_LIMIT]]
    rows = []
    for row in _list(params, "rows")[:ROW_LIMIT]:
        if not isinstance(row, list):
            raise UserError("The request contains an invalid value.")
        rows.append([_text(cell) for cell in row[:COLUMN_LIMIT]])
    return columns, rows


def _model(params: dict) -> tuple[dict, str]:
    title = text_param(params, "title", TITLE_LIMIT, label="title").strip()
    columns, rows = _table(params)
    model = {"report": _pick(dict_param(params, "report"), REPORT_FIELDS), "columns": columns, "rows": rows,
             "org": _pick(dict_param(params, "org"), ORG_FIELDS)}
    return model, title


def _layout_source() -> str:
    return (TEMPLATES_DIR / LAYOUT_FILE).read_text("utf-8")


# @region vulnerable
def vulnerable_render(params: dict, ctx: dict) -> dict:
    model, title = _model(params)
    env = Environment(autoescape=True)
    # The title is written into the layout so that it can use report fields such as {{ report.period }}
    # ("Revenue for {{ report.period }}"). Without a title the layout prints the report's name.
    source = _layout_source().replace(TITLE_SLOT, title or DEFAULT_TITLE)
    try:
        html = env.from_string(source).render(**model)  # SINK
    except Exception as exc:  # noqa: BLE001 - returned to the GraphQL client as an error
        raise UserError(template_error(exc)) from None
    return {"html": html}
# @endregion


# @region secure
_SECURE_ENV = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=select_autoescape(["html"]),
    undefined=StrictUndefined,
)


def secure_render(params: dict, ctx: dict) -> dict:
    model, title = _model(params)
    try:
        # The layout is a fixed file; the title is a value that {{ title }} prints as escaped text.
        html = _SECURE_ENV.get_template(LAYOUT_FILE).render(**model, title=title or model["report"]["name"])
    except jinja2.TemplateError:
        raise UserError(GENERIC_TEMPLATE_ERROR) from None
    return {"html": html}
# @endregion

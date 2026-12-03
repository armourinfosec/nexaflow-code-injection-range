"""Help centre themes for the GraphQL API v2 (api-gql-vh-theme-snippets).

A help centre theme has a layout and up to ten named snippets (a header, a footer, a banner). The layout and
the snippets are written in the theme template language (Jinja2); the layout includes a snippet with
``{{ snippet("header") }}`` and snippets may include other snippets. The GraphQL API previews a theme with a
sample page of articles before it is published.
"""
from __future__ import annotations

import re

from jinja2 import Environment
from jinja2.exceptions import TemplateRuntimeError
from jinja2.sandbox import ImmutableSandboxedEnvironment, SandboxedEnvironment
from markupsafe import Markup

from ..errors import UserError
from .common import GENERIC_TEMPLATE_ERROR, dict_param, template_error, text_param

LAB_ID = "api-gql-vh-theme-snippets"
OPERATIONS = {"theme.preview": ("vulnerable_preview", "secure_preview", 5)}

NAME_LIMIT = 80
LAYOUT_LIMIT = 4_096
SNIPPET_LIMIT = 4_096
MAX_SNIPPETS = 10
MAX_ARTICLES = 20
MAX_DEPTH = 3
SNIPPET_NAME = re.compile(r"^[a-z0-9_-]{1,40}$")
DEFAULT_LAYOUT = ('<header class="hc-header">{{ snippet("header") }}</header>'
                  '<main><h1>{{ page.title }}</h1><p>{{ page.intro }}</p><ul>'
                  '{% for a in page.articles %}<li><strong>{{ a.title }}</strong> {{ a.summary }}</li>{% endfor %}'
                  '</ul></main><footer class="hc-footer">{{ snippet("footer") }}</footer>')


def _inputs(params: dict) -> tuple[str, dict[str, str], dict]:
    name = text_param(params, "name", NAME_LIMIT, label="theme name").strip()
    layout = text_param(params, "layout", LAYOUT_LIMIT, label="layout")
    raw = params.get("snippets") or []
    if not isinstance(raw, list):
        raise UserError("The request contains an invalid value.")
    if len(raw) > MAX_SNIPPETS:
        raise UserError(f"A theme can have at most {MAX_SNIPPETS} snippets.")
    snippets: dict[str, str] = {}
    for item in raw:
        item = item if isinstance(item, dict) else {}
        snippet_name = str(item.get("name") or "").strip()
        if not SNIPPET_NAME.match(snippet_name):
            raise UserError("Snippet names use lowercase letters, digits, hyphens and underscores "
                            "(up to 40 characters).")
        if snippet_name in snippets:
            raise UserError(f"The theme has two snippets named {snippet_name}.")
        snippets[snippet_name] = text_param(item, "body", SNIPPET_LIMIT, label="snippet")
    page = dict_param(params, "page")
    articles = page.get("articles") if isinstance(page.get("articles"), list) else []
    context = {
        "theme": {"name": name},
        "page": {"title": str(page.get("title", "") or ""), "intro": str(page.get("intro", "") or ""),
                 "articles": [{k: str(a.get(k, "") or "") for k in ("title", "summary")}
                              for a in articles[:MAX_ARTICLES] if isinstance(a, dict)]},
        "org": {k: str(dict_param(params, "org").get(k, "") or "") for k in ("name", "support_email")},
    }
    return layout if layout.strip() else DEFAULT_LAYOUT, snippets, context


def _snippet_function(env: Environment, snippets: dict[str, str], context: dict):
    """``snippet(name)``: the named snippet rendered with the page's data (unknown snippets render nothing)."""
    depth = [0]

    def snippet(name) -> Markup:
        body = snippets.get(str(name))
        if body is None:
            return Markup("")
        if depth[0] >= MAX_DEPTH:
            raise TemplateRuntimeError(f"Snippets can be nested at most {MAX_DEPTH} levels deep.")
        depth[0] += 1
        try:
            return Markup(env.from_string(body).render({**context, "snippet": snippet}))
        finally:
            depth[0] -= 1

    return snippet


# @region vulnerable
_LAYOUT_ENV = SandboxedEnvironment(autoescape=True)      # layouts are written by any theme editor
_SNIPPET_ENV = Environment(autoescape=True)              # snippets are small HTML fragments


def vulnerable_preview(params: dict, ctx: dict) -> dict:
    layout, snippets, context = _inputs(params)
    snippet = _snippet_function(_SNIPPET_ENV, snippets, context)      # SINK (snippets: a plain Environment)
    try:
        return {"html": _LAYOUT_ENV.from_string(layout).render({**context, "snippet": snippet})}
    except Exception as exc:  # noqa: BLE001 - shown to the theme editor
        raise UserError(template_error(exc)) from None
# @endregion


# @region secure
_SECURE_ENV = ImmutableSandboxedEnvironment(autoescape=True)


def secure_preview(params: dict, ctx: dict) -> dict:
    layout, snippets, context = _inputs(params)
    # The layout and every snippet it includes render in the same sandbox, over plain data.
    snippet = _snippet_function(_SECURE_ENV, snippets, context)
    try:
        return {"html": _SECURE_ENV.from_string(layout).render({**context, "snippet": snippet})}
    except Exception:  # noqa: BLE001
        raise UserError(GENERIC_TEMPLATE_ERROR) from None
# @endregion

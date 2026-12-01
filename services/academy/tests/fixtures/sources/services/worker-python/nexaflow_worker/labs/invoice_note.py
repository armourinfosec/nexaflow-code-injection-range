"""Fixture lab module."""
from jinja2 import Environment

ENV = Environment(autoescape=True)


# @region vulnerable
def vulnerable_preview(params, ctx):
    source = LAYOUT.replace("<!--customer-note-->", params["customer_note"])
    return {"html": ENV.from_string(source).render(invoice=params["invoice"])}
# @endregion


# @region secure
def secure_preview(params, ctx):
    template = ENV.get_template("invoice.html")
    return {"html": template.render(invoice=params["invoice"], note=params["customer_note"])}
# @endregion

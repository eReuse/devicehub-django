from django import template

from dashboard.sidebar import build_sidebar, find_path

register = template.Library()


@register.inclusion_tag("sidebar.html", takes_context=True)
def sidebar(context):
    """The left sidebar, with the entry of the current view marked."""
    entries = build_sidebar(
        context.get("user"), context.get("lot_tags", ()),
        context.get("sidebar_states", ()))
    key = context.get("sidebar_entry", "")
    return {
        "entries": entries,
        "active_keys": [entry.key for entry in find_path(entries, key)],
        "unassigned_count": context.get("unassigned_count"),
    }

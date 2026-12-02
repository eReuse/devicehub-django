from django import template

register = template.Library()

@register.inclusion_tag("pagination.html", takes_context=True)
def render_pagination(context, page_number, total_pages, limit=10, search="", sort="", query_param="lquery"):
    """
    Template tag for render pagination

    Args:
    - page_number: number of actual page
    - total_pages: total pages.
    - query_param: name of the GET parameter holding ``search`` (e.g.
      ``gquery`` or ``lquery``), so pagination links keep the active search.

    Use it template: {% render_pagination page_number total_pages sort%}
    """
    return {
        "request": context["request"],
        "page_number": page_number,
        "total_pages": total_pages,
        "limit": limit,
        "search": search,
        "sort": sort,
        "query_param": query_param,
    }

from datetime import date, timedelta

from django.conf import settings
from django.template.loader import render_to_string
from django.utils import translation
from django.utils.translation import gettext_lazy as _

LABELS = {
    "desktop": _("Desktop computers"),
    "laptop": _("Laptops"),
    "smartphone": _("Smartphones"),
    "tablet": _("Tablets"),
    "other": _("Other products"),
}
ACTIVITY_LABELS = {
    "received": _("Received"),
    "refurbished": _("Refurbished for reuse"),
    "delivered": _("Delivered"),
    "recycling": _("Destined for recycling"),
    "recycled": _("Handed over to a recycler"),
}
STOCK_LABELS = {
    "received": _("Received, not yet processed"),
    "review": _("Under review, repair or preparation"),
    "blocked": _("Waiting for the donor to unlock"),
    "refurbished": _("Ready for reuse"),
    "delivered": _("Delivered, in reuse"),
    "recycling": _("To be dismantled or recycled"),
    "recycled": _("Handed over to a recycler"),
}


def _bars(items):
    top = max([n for _label, n in items] or [0]) or 1
    return [{"label": label, "count": n, "width": round(100 * n / top, 1)}
            for label, n in items]


def _context(report):
    impact = report["impact"]
    activity = report["activity"]
    rows = impact["by_category"]
    return {
        "report": report,
        "start": date.fromisoformat(report["period"]["start"]),
        "last": date.fromisoformat(report["period"]["end"]) - timedelta(days=1),
        "columns": [ACTIVITY_LABELS[k] for k in activity],
        "rows": [
            {"label": LABELS[c],
             "counts": [a["by_category"].get(c, 0) for a in activity.values()]}
            for c in LABELS
            if any(c in a["by_category"] for a in activity.values())
        ],
        "totals": [a["total"] for a in activity.values()],
        "activity": _bars([(ACTIVITY_LABELS[k], a["total"]) for k, a in activity.items()]),
        "stock": _bars([(STOCK_LABELS[k], n) for k, n in report["stock_at_end"].items()]),
        "factor_rows": [{**r, "label": LABELS[r["category"]]} for r in rows],
        "has_phones": any(r["access_kg"] is None for r in rows),
        "has_computers": bool(impact["reuse_hours"]),
        "other_country": any(r["factor_country"] != report["country"] for r in rows),
    }


def render_html(report, first_language="en"):
    """One self-contained page in every language of the interface.

    It needs no other files or requests. The language links work without
    JavaScript; only the scenario control needs it.
    """
    codes = [code for code, _name in settings.LANGUAGES]
    codes.sort(key=lambda code: code != first_language)
    context = _context(report)
    articles = []
    for code in codes:
        with translation.override(code):
            articles.append({
                "code": code,
                "name": translation.get_language_info(code)["name_local"],
                "html": render_to_string(
                    "impact_report/article.html", {**context, "language": code}),
            })
    return render_to_string("impact_report/report.html", {
        "report": report,
        "articles": articles,
        "scenario_rows": [
            {k: r[k] for k in ("count", "avoided_kg", "access_kg")}
            for r in report["impact"]["by_category"]
        ],
    })

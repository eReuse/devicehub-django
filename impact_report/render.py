from base64 import b64encode
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote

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
    period, donation = report["period"], report["donation"]
    return {
        "report": report,
        "start": period and date.fromisoformat(period["start"]),
        "last": period and date.fromisoformat(period["end"]) - timedelta(days=1),
        "donation": donation,
        "until": donation and date.fromisoformat(donation["followed_until"]),
        "lots": [
            {**lot, "registered": date.fromisoformat(lot["registered"])}
            for lot in (donation["lots"] if donation else [])
        ],
        "columns": [ACTIVITY_LABELS[k] for k in activity],
        "rows": [
            {"label": LABELS[c],
             "counts": [(ACTIVITY_LABELS[k], a["by_category"].get(c, 0))
                        for k, a in activity.items()]}
            for c in LABELS
            if any(c in a["by_category"] for a in activity.values())
        ],
        "totals": [(ACTIVITY_LABELS[k], a["total"]) for k, a in activity.items()],
        "activity": _bars([(ACTIVITY_LABELS[k], a["total"]) for k, a in activity.items()]),
        "stock": _bars([(STOCK_LABELS[k], n) for k, n in report["stock_at_end"].items()]),
        "factor_rows": [{**r, "label": LABELS[r["category"]]} for r in rows],
        "has_phones": any(r["access_kg"] is None for r in rows),
        "has_computers": bool(impact["reuse_hours"]),
        "other_country": any(r["factor_country"] != report["country"] for r in rows),
    }


# The page carries the logo inside, once for each language.
MAX_LOGO_BYTES = 300_000


def read_logo(path):
    """An image file as a data URI. Raises ValueError if it cannot be used."""
    data = Path(path).read_bytes()
    if data.startswith(b"\x89PNG\r\n"):
        kind = "png"
    elif data.startswith(b"\xff\xd8\xff"):
        kind = "jpeg"
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        kind = "webp"
    elif b"<svg" in data[:4000]:
        kind = "svg+xml"
    else:
        raise ValueError(f"'{path}' is not an SVG, PNG, JPEG or WebP image.")
    if len(data) > MAX_LOGO_BYTES:
        raise ValueError(
            f"'{path}' is too big for a logo: {len(data) // 1000} kB, "
            f"the maximum is {MAX_LOGO_BYTES // 1000} kB.")
    return f"data:image/{kind};base64,{b64encode(data).decode()}"


def _icon():
    """The logo as the icon of the page, on the light colour of the header."""
    symbol = render_to_string("impact_report/logo.html")
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="864 23 308 308">'
        '<rect x="864" y="23" width="308" height="308" rx="40" fill="#f4f4f4"/>'
        + symbol[symbol.index("<g"):symbol.index("</symbol>")] + "</svg>"
    )
    return "data:image/svg+xml," + quote(svg)


def render_html(report, first_language="en", logo=None, data_url="report.json"):
    """One self-contained page in every language of the interface.

    ``logo`` is the one of the institution, from ``read_logo`` or an address.
    ``data_url`` is the address of the data, or None if it is not available.
    It needs no other files or requests. The language links work without
    JavaScript; only the scenario control needs it.
    """
    codes = [code for code, _name in settings.LANGUAGES]
    codes.sort(key=lambda code: code != first_language)
    context = {
        **_context(report),
        "logo": logo,
        "data_url": data_url,
        "languages": [
            {"code": code, "name": translation.get_language_info(code)["name_local"]}
            for code in codes
        ],
    }
    articles = []
    for code in codes:
        with translation.override(code):
            articles.append({
                "code": code,
                "html": render_to_string(
                    "impact_report/article.html", {**context, "language": code}),
            })
    return render_to_string("impact_report/report.html", {
        "report": report,
        "articles": articles,
        "icon": _icon(),
        "scenario_rows": [
            {k: r[k] for k in ("count", "avoided_kg", "access_kg")}
            for r in report["impact"]["by_category"]
        ],
    })

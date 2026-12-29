from hashlib import sha256

from django.conf import settings
from django.core.cache import cache
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode
from django.utils.text import slugify
from django.utils.translation import get_language, gettext_lazy as _
from django.views.generic import TemplateView, View

from impact_report import sharing
from impact_report.render import render_html
from impact_report.services import (
    ReportError, build_report, donation_lots, parse_period, resolve_states,
)
from lot.models import Lot
from lot.views import DashboardLotMixing

# A report reads the whole inventory of the institution. The shared ones are
# kept for a while, so that reloading a page does not slow down the server.
SHARED_CACHE_SECONDS = 15 * 60


def report_response(request, lot, donor, shared=False):
    """The report of ``lot`` or, with ``donor``, of all the lots of that donor."""
    institution = lot.owner
    language = get_language() or "en"
    period, text = None, ""
    try:
        if donor and request.GET.get("period"):
            text = request.GET["period"]
            period = parse_period(text)

        saved = key = None
        if shared:
            parts = (institution.pk, lot.pk, donor and donor.email.lower(), period, language)
            key = "impact_report:" + sha256(repr(parts).encode()).hexdigest()
            saved = cache.get(key)
        if saved is None:
            lots = [lot]
            if donor:
                lots = donation_lots(institution, donors=[donor.email], period=period)
            report = build_report(
                institution, *(period or (None, None)), resolve_states(institution), lots=lots)
            logo = institution.logo or ""
            html = render_html(
                report, language,
                logo if logo.startswith(("https://", "http://")) else None, data_url=None)
            saved = html, report["donation"]["name"]
            if key:
                cache.set(key, saved, SHARED_CACHE_SECONDS)
    except ReportError as err:
        raise Http404(str(err))

    html, name = saved
    response = HttpResponse(html)
    if "download" in request.GET:
        name = slugify(f"impact {institution.name} {name or ''} {text}")
        response["Content-Disposition"] = f'attachment; filename="{name}.html"'
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["Referrer-Policy"] = "no-referrer"
    response["Cache-Control"] = "private, max-age=300" if shared else "private, no-store"
    return response


class LotReportMixin(DashboardLotMixing):
    """For administrators and for the circuit manager of the lot."""

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if not self.request.user.is_admin and not self.is_circuit_manager:
            raise Http404
        # A circuit manager is in charge of this lot, not of the other ones.
        self.report_donor = context["donor"] if self.request.user.is_admin else None
        return context


class LotReportView(LotReportMixin, TemplateView):
    """The reports of a lot and of its donor, with the addresses to share them."""

    template_name = "impact_report/lot.html"
    title = _("Impact report")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        reports = [self.report(_("This donation"))]
        donor = self.report_donor
        if donor:
            lots = donation_lots(self.lot.owner, donors=[donor.email])
            reports.append(self.report(_("All the donations of this donor"), donor, len(lots)))
            years = {
                (timezone.localtime(lot.created) if timezone.is_aware(lot.created)
                 else lot.created).year for lot in lots
            }
            for year in sorted(years, reverse=True):
                reports.append(self.report(
                    _("Donations of this donor in %(year)s") % {"year": year},
                    donor, period=year))

        try:
            resolve_states(self.lot.owner)
        except ReportError as err:
            context["error"] = str(err)
        context["reports"] = reports
        context["public_links"] = settings.IMPACT_PUBLIC_LINKS
        context["valid_until"] = sharing.valid_until()
        context["breadcrumb"] = [
            (_("Lots"), reverse("dashboard:unassigned")),
            (self.lot.type.name, reverse("lot:tags", args=[self.lot.type.pk])),
            (self.lot.name, reverse("dashboard:lot", args=[self.lot.pk])),
            (_("Impact report"), None),
        ]
        return context

    def report(self, title, donor=None, lots=None, period=None):
        period = {"period": period} if period else {}
        view = reverse("impact_report:view", args=[self.lot.pk])
        query = {**({"of": "donor"} if donor else {}), **period}
        report = {
            "title": title,
            "lots": lots,
            "url": f"{view}?{urlencode(query)}",
            "download": f"{view}?{urlencode({**query, 'download': 1})}",
        }
        if settings.IMPACT_PUBLIC_LINKS:
            token = sharing.donor_token(donor) if donor else sharing.lot_token(self.lot)
            path = reverse("impact_report:shared", args=[self.lot.pk, token])
            # Behind a proxy Django may not know that the site uses https, and
            # the token must not travel without encryption.
            secure = self.request.is_secure() or not settings.DEBUG
            report["shared"] = (
                f"{'https' if secure else 'http'}://{self.request.get_host()}{path}"
                + (f"?{urlencode(period)}" if period else ""))
        return report


class LotReportPageView(LotReportMixin, TemplateView):
    """One of the reports of LotReportView, for the same users."""

    def get(self, request, *args, **kwargs):
        self.get_context_data(**kwargs)
        donor = None
        if request.GET.get("of") == "donor":
            donor = self.report_donor
            if not donor:
                raise Http404
        return report_response(request, self.lot, donor)


class SharedReportView(View):
    """A report for whoever has its address, without an account."""

    def get(self, request, pk, token):
        if not settings.IMPACT_PUBLIC_LINKS:
            raise Http404
        lot = get_object_or_404(Lot.objects.select_related("owner"), pk=pk)
        found, donor = sharing.find_shared(lot, token)
        if not found:
            raise Http404
        return report_response(request, lot, donor, shared=True)

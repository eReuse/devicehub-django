from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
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


class LotReportView(DashboardLotMixing, TemplateView):
    """The reports of a lot and of its donor, with the addresses to share them."""

    template_name = "impact_report/lot.html"
    title = _("Impact report")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if not self.request.user.is_admin and not self.is_circuit_manager:
            raise Http404

        reports = [self.report(_("This donation"), sharing.lot_token(self.lot))]
        donor = context["donor"]
        # A circuit manager is in charge of this lot, not of the other ones.
        if donor and self.request.user.is_admin:
            lots = donation_lots(self.lot.owner, donors=[donor.email])
            token = sharing.donor_token(donor)
            reports.append(self.report(_("All the donations of this donor"), token, len(lots)))
            years = {
                (timezone.localtime(lot.created) if timezone.is_aware(lot.created)
                 else lot.created).year for lot in lots
            }
            for year in sorted(years, reverse=True):
                reports.append(self.report(
                    _("Donations of this donor in %(year)s") % {"year": year},
                    token, period=year))

        try:
            resolve_states(self.lot.owner)
        except ReportError as err:
            context["error"] = str(err)
        context["reports"] = reports
        context["breadcrumb"] = [
            (_("Lots"), reverse("dashboard:unassigned")),
            (self.lot.type.name, reverse("lot:tags", args=[self.lot.type.pk])),
            (self.lot.name, reverse("dashboard:lot", args=[self.lot.pk])),
            (_("Impact report"), None),
        ]
        return context

    def report(self, title, token, lots=None, period=None):
        path = reverse("impact_report:shared", args=[self.lot.pk, token])
        query = f"?period={period}" if period else ""
        return {
            "title": title,
            "lots": lots,
            "url": self.request.build_absolute_uri(path + query),
            "download": f"{path}{query}{'&' if query else '?'}download=1",
        }


class SharedReportView(View):
    """A report for whoever has its address, without an account."""

    def get(self, request, pk, token):
        lot = get_object_or_404(Lot.objects.select_related("owner"), pk=pk)
        institution = lot.owner
        donor = sharing.donor_with_token(lot, token)
        if not donor and not sharing.is_lot_token(lot, token):
            raise Http404
        period = None
        try:
            if donor:
                if request.GET.get("period"):
                    period = parse_period(request.GET["period"])
                lots = donation_lots(institution, donors=[donor.email], period=period)
            else:
                lots = [lot]
            report = build_report(
                institution, *(period or (None, None)), resolve_states(institution), lots=lots)
        except ReportError as err:
            raise Http404(str(err))

        logo = institution.logo or ""
        html = render_html(
            report, get_language() or "en",
            logo if logo.startswith(("https://", "http://")) else None, data_url=None)
        response = HttpResponse(html)
        if "download" in request.GET:
            name = slugify(f"impact {institution.name} {report['donation']['name'] or ''} "
                           f"{request.GET.get('period', '')}")
            response["Content-Disposition"] = f'attachment; filename="{name}.html"'
        response["X-Robots-Tag"] = "noindex, nofollow"
        response["Referrer-Policy"] = "no-referrer"
        response["Cache-Control"] = "private, max-age=300"
        return response

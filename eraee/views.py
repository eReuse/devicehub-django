import logging
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.urls import reverse, reverse_lazy
from django.utils.translation import gettext_lazy as _
from django.views import View
from django.views.generic.base import TemplateView
from django.views.generic.edit import FormView, UpdateView

from admin.views import AdminWriteView
from dashboard.mixins import DashboardView, Http403
from device.models import DeviceType
from eraee import report
from eraee.exporter import LotDeclarationExport
from eraee.forms import (
    DeviceTypeWasteMappingForm,
    DonorWasteDeclarationForm,
    InstitutionWasteRegistrationForm,
    LotWasteMovementForm,
)
from eraee.models import (
    DeviceTypeWasteMapping,
    DonorWasteDeclaration,
    InstitutionWasteRegistration,
    LotWasteMovement,
    WasteCatalogEntry,
)
from lot.models import DonationOffer, Donor
from lot.views import DashboardLotMixing, DonorAnswerMixin, SubmitOfferMixin

logger = logging.getLogger('django')


class EraeeEnabledMixin:
    """The whole app is behind the DEVICEHUB_ERAEE setting."""

    def dispatch(self, request, *args, **kwargs):
        if not settings.ERAEE_ENABLED:
            raise Http404
        return super().dispatch(request, *args, **kwargs)


class EraeeAdminView(EraeeEnabledMixin, AdminWriteView):
    section = "admin"


class RegistrationView(EraeeAdminView, UpdateView):
    template_name = "eraee/registration.html"
    title = _("e-RAEE registration")
    subtitle = _("How the organization is registered as a WEEE manager")
    breadcrumb = [(_("Admin"), reverse_lazy("admin:panel")), (_("e-RAEE registration"), None)]
    model = InstitutionWasteRegistration
    form_class = InstitutionWasteRegistrationForm
    success_url = reverse_lazy("eraee:registration")

    def get_object(self, queryset=None):
        obj, _created = InstitutionWasteRegistration.objects.get_or_create(
            institution=self.request.user.institution)
        return obj

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        institution = self.request.user.institution
        # A posted form writes its values onto self.object even when invalid:
        # the status describes what is saved.
        saved = InstitutionWasteRegistration.objects.get(pk=self.object.pk)
        context.update({
            'institution': institution,
            'missing': saved.missing(),
            'catalogs_loaded': WasteCatalogEntry.objects.exists(),
            'mapped_types': DeviceTypeWasteMapping.objects.filter(
                device_type__institution=institution).count(),
            'total_types': DeviceType.objects.filter(institution=institution).count(),
        })
        return context

    def form_valid(self, form):
        logger.info(f"User {self.request.user.id} updated the e-RAEE registration of institution {self.request.user.institution_id}.")
        messages.success(self.request, _("e-RAEE registration saved."))
        return super().form_valid(form)


class DeviceTypeMappingView(EraeeAdminView, TemplateView):
    """All the product types of the organization, each with its e-RAEE codes."""

    template_name = "eraee/device_type_mapping.html"
    title = _("e-RAEE codes of product types")
    subtitle = _("What each product type is for e-RAEE")
    breadcrumb = [
        (_("Admin"), reverse_lazy("admin:panel")),
        (_("Product Types"), reverse_lazy("admin:devicetypes_panel")),
        (_("e-RAEE codes"), None),
    ]

    def rows(self, data=None):
        institution = self.request.user.institution
        types = DeviceType.objects.filter(institution=institution).order_by('order')
        mappings = {
            m.device_type_id: m for m in DeviceTypeWasteMapping.objects.filter(
                device_type__institution=institution)
        }
        cache = {}
        rows = []
        for device_type in types:
            instance = mappings.get(device_type.pk) or DeviceTypeWasteMapping(device_type=device_type)
            form = DeviceTypeWasteMappingForm(
                data=data, instance=instance, prefix=f"type-{device_type.pk}",
                catalog_cache=cache,
            )
            rows.append((device_type, form))
        return rows

    def get_context_data(self, rows=None, **kwargs):
        context = super().get_context_data(**kwargs)
        rows = rows if rows is not None else self.rows()
        context.update({
            'rows': rows,
            'catalogs_loaded': WasteCatalogEntry.objects.exists(),
        })
        return context

    def post(self, request, *args, **kwargs):
        rows = self.rows(data=request.POST)
        if not all(form.is_valid() for _type, form in rows):
            messages.error(request, _("Some product types have errors. Nothing was saved."))
            return self.render_to_response(self.get_context_data(rows=rows))

        saved = removed = 0
        with transaction.atomic():
            for _type, form in rows:
                if form.is_empty():
                    if form.instance.pk:
                        form.instance.delete()
                        removed += 1
                elif form.has_changed() or not form.instance.pk:
                    form.save()
                    saved += 1
        logger.info(f"User {request.user.id} updated {saved} e-RAEE product type mappings ({removed} removed).")
        messages.success(request, _("e-RAEE codes saved."))
        return redirect(reverse("eraee:device_types"))


class CatalogView(EraeeEnabledMixin, DashboardView, View):
    """JSON list of a catalog, for the selects that depend on another one
    (municipalities of a province)."""

    ALLOWED = {WasteCatalogEntry.Catalog.MUNICIPALITY}

    def get(self, request, catalog):
        if catalog not in self.ALLOWED:
            raise Http404
        parent = request.GET.get('parent', '')
        if not parent:
            return JsonResponse({'results': []})
        entries = WasteCatalogEntry.entries(catalog, parent_code=parent)
        return JsonResponse({
            'results': [{'code': e.code, 'label': str(e)} for e in entries],
        })


class DonorDeclarationMixin:
    """The donor of a lot of an organization that uses e-RAEE, and its
    answers (a new, unsaved declaration if it has not answered yet)."""

    donor = None

    def get_donor(self, donor):
        if not InstitutionWasteRegistration.is_active(donor.lot.owner):
            raise Http404
        self.donor = donor

    def get_declaration(self):
        try:
            return self.donor.waste_declaration
        except DonorWasteDeclaration.DoesNotExist:
            return DonorWasteDeclaration(donor=self.donor)


class DonorAnswerView(EraeeEnabledMixin, DonorDeclarationMixin, DonorAnswerMixin, FormView):
    """The questions on the donor web page, before accepting the lot. No
    login: like the rest of the donor web, the link is the credential."""

    template_name = "eraee/donor_answer.html"
    form_class = DonorWasteDeclarationForm

    def dispatch(self, request, *args, **kwargs):
        self.get_donor(get_object_or_404(Donor, id=kwargs['id'], lot_id=kwargs['pk']))
        if self.donor.reconciliation:
            # Already accepted: the answers can no longer change from here.
            return redirect('lot:web_donor', self.donor.lot_id, self.donor.id)
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['instance'] = self.get_declaration()
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['object'] = self.donor
        context['devices_count'] = self.donor.lot.devicelot_set.values('device_id').distinct().count()
        return context

    def form_valid(self, form):
        declaration = form.save(commit=False)
        declaration.answered_at = timezone.now()
        declaration.save()
        logger.info(f"Donor {self.donor.id} answered the e-RAEE questions of lot {self.donor.lot_id}.")
        # Go on with the usual acceptance: reconciliation and notifications.
        self.accept_donor(self.donor)
        return redirect('lot:web_donor', self.donor.lot_id, self.donor.id)


class OfferAnswerView(EraeeEnabledMixin, SubmitOfferMixin, FormView):
    """The same questions, for a donor that sends a donation offer: the last
    step before sending it. No login: the link is the credential."""

    template_name = "eraee/offer_answer.html"
    form_class = DonorWasteDeclarationForm

    def dispatch(self, request, *args, **kwargs):
        self.offer = get_object_or_404(DonationOffer, id=kwargs['id'])
        if not InstitutionWasteRegistration.is_active(self.offer.owner):
            raise Http404
        if not self.offer.is_open:
            return redirect('lot:web_offer', self.offer.id)
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        try:
            declaration = self.offer.waste_declaration
        except DonorWasteDeclaration.DoesNotExist:
            # What the donor already said in the offer.
            declaration = DonorWasteDeclaration(
                offer=self.offer, name=self.offer.name, estimated_units=self.offer.units,
            )
        kwargs['instance'] = declaration
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['object'] = self.offer
        return context

    def form_valid(self, form):
        declaration = form.save(commit=False)
        declaration.answered_at = timezone.now()
        declaration.save()
        self.submit_offer(self.offer)
        return redirect('lot:web_offer', self.offer.id)


class DonorDeclarationView(EraeeEnabledMixin, DonorDeclarationMixin, DashboardLotMixing, UpdateView):
    """The donor's answers, from the lot. Users authorized to declare can
    correct them, or fill them in if the donor answered by other means."""

    template_name = "eraee/donor_declaration.html"
    title = _("Donor answers")
    form_class = DonorWasteDeclarationForm

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            self.pk = kwargs['pk']
            self.get_lot()
            self.get_donor(get_object_or_404(Donor, lot=self.lot))
            # The answers feed the e-RAEE entry declaration.
            if not InstitutionWasteRegistration.can_declare(request.user):
                raise Http403
        return super().dispatch(request, *args, **kwargs)

    def get_object(self, queryset=None):
        return self.get_declaration()

    def get_success_url(self):
        return reverse('lot:del_donor', args=[self.lot.pk])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['breadcrumb'] = [
            (_("Lots"), reverse("dashboard:unassigned")),
            (self.lot.type.name, reverse("lot:tags", args=[self.lot.type.pk])),
            (self.lot.name, reverse("dashboard:lot", args=[self.lot.pk])),
            (_("Donor answers"), None),
        ]
        return context

    def form_valid(self, form):
        logger.info(f"User {self.request.user.id} updated the donor answers of lot {self.lot.pk}.")
        messages.success(self.request, _("Donor answers saved."))
        return super().form_valid(form)


class LotEraeeView(EraeeEnabledMixin, DashboardLotMixing, UpdateView):
    """The e-RAEE tab of a lot: the details of the movement, what is wrong or
    missing, the lines to declare and the sheet to type them into e-RAEE.

    Everyone who sees the lot sees the tab; only users authorized to declare
    edit the movement and download the sheet.
    """

    template_name = "eraee/lot_eraee.html"
    title = _("e-RAEE")
    form_class = LotWasteMovementForm
    export_trigger_param = '_export'
    export_formats = ['xlsx', 'csv']

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            self.pk = kwargs['pk']
            self.get_lot()
            if not InstitutionWasteRegistration.is_active(self.lot.owner):
                raise Http404
            self.can_declare = InstitutionWasteRegistration.can_declare(request.user)
        return super().dispatch(request, *args, **kwargs)

    def get_object(self, queryset=None):
        try:
            return self.lot.waste_movement
        except LotWasteMovement.DoesNotExist:
            # Not saved yet: proposed from what the donor answered.
            return LotWasteMovement.from_donor(self.lot)

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        if not self.can_declare:
            for field in form.fields.values():
                field.disabled = True
        return form

    def get_success_url(self):
        return reverse('eraee:lot', args=[self.lot.pk])

    def report(self, movement):
        """Lines, grouped lines and issues of the lot for ``movement``."""
        registration = InstitutionWasteRegistration.objects.get(institution=self.lot.owner)
        lines = report.device_lines(self.lot, movement)
        grouped = report.grouped_lines(self.lot, movement, lines=lines)
        issues = report.validate(self.lot, movement, lines=lines)
        if not movement.pk:
            issues.insert(0, report.Issue(
                report.Issue.ERROR, _("The e-RAEE details of the movement are not saved yet.")))
        return registration, lines, grouped, issues

    def get(self, request, *args, **kwargs):
        export_format = request.GET.get(self.export_trigger_param)
        if export_format in self.export_formats:
            if not self.can_declare:
                raise Http403
            movement = self.get_object()
            registration, lines, grouped, issues = self.report(movement)
            if any(issue.is_error for issue in issues):
                messages.error(request, _("Fix the errors before downloading the e-RAEE sheet."))
                return redirect(self.get_success_url())
            logger.info(f"User {request.user.id} exported the e-RAEE sheet of lot {self.lot.pk}.")
            return LotDeclarationExport(
                self.lot, movement, registration, lines, grouped, issues,
            ).create_export(export_format)
        return super().get(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        if not self.can_declare:
            raise Http403
        return super().post(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # The saved movement, not the posted one: an invalid form is not checked.
        movement = self.get_object()
        _registration, lines, grouped, issues = self.report(movement)
        context.update({
            'movement': movement,
            'can_declare': self.can_declare,
            'lines': lines,
            'grouped': grouped,
            'errors': [i for i in issues if i.is_error],
            'warnings': [i for i in issues if not i.is_error],
            'total_units': len(lines),
            'total_weight': sum((l.weight_kg for l in lines if l.weight_kg is not None),
                                Decimal('0')),
            'breadcrumb': [
                (_("Lots"), reverse("dashboard:unassigned")),
                (self.lot.type.name, reverse("lot:tags", args=[self.lot.type.pk])),
                (self.lot.name, reverse("dashboard:lot", args=[self.lot.pk])),
                (_("e-RAEE"), None),
            ],
        })
        return context

    def form_valid(self, form):
        form.instance.lot = self.lot
        logger.info(f"User {self.request.user.id} updated the e-RAEE details of lot {self.lot.pk}.")
        messages.success(self.request, _("e-RAEE details saved."))
        return super().form_valid(form)

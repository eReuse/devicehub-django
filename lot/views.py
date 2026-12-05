import ast
import logging
import datetime

from django.conf import settings
from django.db import IntegrityError
from utils.icons import get_icon_by_type
from django.urls import reverse_lazy, reverse
from django.shortcuts import get_object_or_404, redirect, Http404, render
from django.contrib import messages
from django.utils import timezone
from django.core.cache import cache
from django.utils.translation import gettext_lazy as _
from django.db.models import Q, Count, Case, When, IntegerField
from django.views.generic.base import TemplateView, View
from django.forms import modelformset_factory, Select
from django.views.generic.edit import (
    CreateView,
    DeleteView,
    UpdateView,
    FormView,
)
from django_tables2 import SingleTableView, RequestConfig
from admin.views import AdminWriteView
from dashboard.mixins import DashboardView
from environmental_impact.models import EnvironmentalImpact
from eraee.models import InstitutionWasteRegistration
from lot.tables import LotTable, BeneficiaryTable
from device.models import Device
from evidence.models import SystemProperty, RootAlias
from environmental_impact.algorithms.algorithm_factory import FactoryEnvironmentImpactAlgorithm
from lot.forms import (
    LotsForm,
    LotSubscriptionForm,
    AddDonorForm,
    DonorAnswerForm,
    BeneficiaryForm,
    DonationOfferForm,
    OfferAcceptForm,
    OfferInviteForm,
    PlaceReturnDeviceForm,
    SelectFormSet
)
from lot.models import (
    Lot,
    LotTag,
    LotProperty,
    LotSubscription,
    Beneficiary,
    Donor,
    DonationOffer,
    DeviceBeneficiary,
)
from dhemail.views import (
    NotifyEmail,
    SubscriptionEmail,
    DonorEmail,
    BeneficiaryInterestedEmail,
    BeneficiaryEmail,
    OfferInvitationEmail,
    OfferSubmittedEmail,
    DonorAnswerEmail,
)


logger = logging.getLogger(__name__)


class LotSuccessUrlMixin():
    success_url = reverse_lazy('dashboard:unassigned')

    def get_success_url(self, lot_tag=None):
        try:
            if lot_tag:
                lot_group = LotTag.objects.only('id').get(
                    owner=self.request.user.institution,
                    name=lot_tag
                )
            else:
                lot_group = LotTag.objects.only('id').get(
                    owner=self.object.owner,
                    name=self.object.type
                )
            return reverse_lazy('lot:tags', args=[lot_group.id])

        except LotTag.DoesNotExist:
            return self.success_url


class NewLotView(LotSuccessUrlMixin, DashboardView, CreateView):
    template_name = "new_lot.html"
    title = _("New lot")
    breadcrumb = [("lot", reverse_lazy("dashboard:unassigned")), ("New lot", None)]
    model = Lot
    fields = (
        "type",
        "name",
        "code",
        "description",
        "archived",
    )

    def get_initial(self):
        initial = super().get_initial()
        type_pk = self.request.GET.get('type')
        if type_pk:
            initial['type'] = type_pk
        return initial

    def get_form(self):
        form = super().get_form()
        form.fields["type"].queryset = LotTag.objects.filter(
            owner=self.request.user.institution,
            inbox=False
        )
        return form

    def form_valid(self, form):
        try:
            form.instance.owner = self.request.user.institution
            form.instance.user = self.request.user
            response = super().form_valid(form)
            messages.success(self.request, _("Lot created successfully."))
            return response

        except IntegrityError:
            messages.error(self.request, _("Lot name is already defined."))
            return self.form_invalid(form)


class DeleteLotsView(LotSuccessUrlMixin, DashboardView, TemplateView ):
    template_name = "delete_lots.html"
    title = _("Delete lot/s")
    breadcrumb = [(_("Lots"), reverse_lazy("dashboard:unassigned")), (_("Delete"), None)]

    def get(self, request, *args, **kwargs):
        selected_ids = request.GET.getlist('select')
        # check ownership
        lots_to_delete = Lot.objects.filter(
            id__in=selected_ids,
            owner=request.user.institution
        )
        if not lots_to_delete.first():
            messages.error(request, _("No lots selected for deletion."))
            return redirect(self.success_url)

        context = {
            'lots': lots_to_delete,
            'lots_with_devices': any(lot.devices.exists() for lot in lots_to_delete),
            'selected_ids': selected_ids,
            'breadcrumb': self.breadcrumb,
            'title': self.title,
        }
        return render(request, self.template_name, context)

    def post(self, request, *args, **kwargs):
        selected_ids = request.POST.getlist('selected_ids')
        lots_to_delete = Lot.objects.filter(
            id__in=selected_ids,
            owner=request.user.institution
        )

        if not lots_to_delete.first():
            messages.error(request, _("No lots selected for deletion."))
            return redirect(self.success_url)

        lot_tag = lots_to_delete.first().type
        deleted_count = lots_to_delete.delete()
        messages.success(request, _("Lots succesfully deleted"))
        return redirect(self.get_success_url(lot_tag=lot_tag))


class EditLotView(LotSuccessUrlMixin, DashboardView, UpdateView):
    template_name = "new_lot.html"
    title = _("Edit lot")
    breadcrumb = [(_("Lot"), reverse_lazy("dashboard:unassigned")), (_("Edit lot"), None)]
    model = Lot
    fields = (
        "type",
        "name",
        "code",
        "description",
        "archived",
    )

    def get_form_kwargs(self):
        pk = self.kwargs.get('pk')
        self.object = get_object_or_404(
            self.model,
            owner=self.request.user.institution,
            pk=pk,
        )
        kwargs = super().get_form_kwargs()
        return kwargs

    def get_form(self):
        form = super().get_form()
        form.fields["type"].queryset = LotTag.objects.filter(
            owner=self.request.user.institution,
            inbox=False
        )
        return form

    def form_valid(self, form):
        messages.success(self.request, _("Lot edited succesfully."))
        response = super().form_valid(form)
        return response


class AddToLotView(DashboardView, FormView):
    template_name = "list_lots.html"
    title = _("Add to lots")
    breadcrumb = [(_("Lot"), reverse_lazy("dashboard:unassigned")), (_("Add to lots"), None)]
    success_url = reverse_lazy('dashboard:unassigned')
    form_class = LotsForm

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        lots = Lot.objects.filter(owner=self.request.user.institution).order_by('-updated')
        lot_tags = LotTag.objects.filter(owner=self.request.user.institution)
        context.update({
            'lots': lots,
            'lot_tags':lot_tags,
        })
        return context

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["institution"] = self.request.user.institution
        return kwargs

    def form_valid(self, form):
        form.devices = self.get_session_devices()
        form.save()
        response = super().form_valid(form)
        messages.success(self.request, _("Products assigned to Lot."))
        return response

    def get_success_url(self):
        return reverse_lazy('dashboard:lot', args=[self.request.POST.getlist('lots')[0]])


class DelToLotView(DashboardView, View):
    #DashboardView will redirect to a GET method
    def get(self, request, *args, **kwargs):
        lot_id = self.kwargs.get('pk')
        selected_devices = self.get_session_devices()

        if not selected_devices:
            messages.error(request, _("No products selected"))
            return redirect(reverse_lazy('dashboard:lot', kwargs={'pk': lot_id}))
        try:
            lot = Lot.objects.filter(
                id=lot_id,
                owner=self.request.user.institution,
            ).first()

            beneficiary = []
            for dev in selected_devices:
                # dev.id may be any physical alias or the root; the stored
                # device_id may be a stale root captured at add time, so
                # match against every alias of the canonical device.
                aliases = RootAlias.physical_aliases(
                    self.request.user.institution, dev.id
                )
                exist = DeviceBeneficiary.objects.filter(
                    beneficiary__lot_id=lot_id, device_id__in=aliases
                ).exclude(status=DeviceBeneficiary.Status.RETURNED).exists()
                if exist:
                    beneficiary.append(dev.shortid)

            if beneficiary:
                for d in beneficiary:
                    msg = _("Product %s have a beneficiary")
                    messages.error(request, msg % d)
                return redirect(reverse_lazy('dashboard:lot', kwargs={'pk': lot_id}))

            for dev in selected_devices:
                lot.remove(dev.id)
            msg = _("Successfully unassigned %d products from the lot")
            messages.success(request, msg % len(selected_devices))

        except Exception as e:
            messages.error(
                request,
                _("Error unassigning products: %s") % str(e))

        return redirect(reverse_lazy('dashboard:lot', kwargs={'pk': lot_id}))


class LotsTagsView(DashboardView, SingleTableView):
    template_name = "lots.html"
    title = _("Lot group")
    breadcrumb = [(_("lots"), None)]
    success_url = reverse_lazy('dashboard:unassigned')
    model = Lot
    table_class = LotTable
    paginate_by = 10

    def get_queryset(self):
        self.pk = self.kwargs.get('pk')
        self.tag = get_object_or_404(LotTag, owner=self.request.user.institution, id=self.pk)
        self.show_archived = self.request.GET.get('show_archived', 'false')
        self.search_query = self.request.GET.get('q', '').strip()

        queryset = Lot.objects.filter(owner=self.request.user.institution, type=self.tag).annotate(
            device_count=Count('devicelot')
        )

        if self.show_archived == 'true':
            queryset = queryset.filter(archived=True)
        elif self.show_archived == 'false':
            queryset = queryset.filter(archived=False)

        if self.search_query:
            queryset = queryset.filter(
                Q(name__icontains=self.search_query) |
                Q(description__icontains=self.search_query) |
                Q(code__icontains=self.search_query)
            )

        sort = self.request.GET.get('sort', '-updated')
        return queryset.order_by(sort)


    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        counts = self.get_counts()

        context.update({
            'title': _("Lot Group") + " - " + self.tag.name,
            'breadcrumb': [(_("Lots"), reverse("dashboard:unassigned")), (self.tag.name, None)],
            'show_archived': self.show_archived,
            'search_query': self.search_query,
            'archived_count': counts['archived_count'],
            'active_count': counts['active_count'],
            'total_count': counts['total_count'],
            'selected_tag_id': self.pk,
        })
        return context

    def get_counts(self):
        cache_key = f"lot_counts_{self.request.user.institution.id}_{self.tag.id}"
        counts = cache.get(cache_key)

        if not counts:
            # calculate archived, open, and total count on a single query
            counts = Lot.objects.filter(owner=self.request.user.institution, type=self.tag).aggregate(
                archived_count=Count(Case(When(archived=True, then=1), output_field=IntegerField())),
                active_count=Count(Case(When(archived=False, then=1), output_field=IntegerField())),
                total_count=Count('id')
            )
            cache.set(cache_key, counts, timeout=250)

        return counts


class DashboardLotMixing(DashboardView):
    lot = None

    def get_context_data(self, **kwargs):
        self.pk = self.kwargs.get('pk')
        context = super().get_context_data(**kwargs)
        self.get_lot()

        self.subscriptions = LotSubscription.objects.filter(
            lot=self.lot,
        )

        if not self.request.user.is_admin:
            self.subscriptions = self.subscriptions.filter(user=self.request.user)

        self.is_shop = self.subscriptions.filter(
            type=LotSubscription.Type.SHOP,
            user=self.request.user
        ).first()

        self.is_circuit_manager = self.subscriptions.filter(
            type=LotSubscription.Type.CIRCUIT_MANAGER,
            user=self.request.user
        ).first()

        beneficiaries = Beneficiary.objects.filter(lot=self.lot)
        donor = Donor.objects.filter(lot=self.lot).first()
        context.update({
            'lot': self.lot,
            'breadcrumb': self.breadcrumb,
            "title": "{} {} - {}".format(_("Lot"), self.lot.name, self.title),
            'subscripted': self.subscriptions.first(),
            'is_circuit_manager': self.is_circuit_manager,
            'is_shop': self.is_shop,
            'donor': donor,
            'beneficiaries': beneficiaries,
            'subscriptions': self.subscriptions,
        })

        return context

    def get_lot(self):
        if self.lot:
            return

        self.lot = get_object_or_404(
            Lot,
            owner=self.request.user.institution,
            id=self.pk
        )


class LotPropertiesView(DashboardLotMixing, TemplateView):
    template_name = "properties.html"
    title = _("Properties")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        properties = LotProperty.objects.filter(
            lot=self.lot,
            owner=self.request.user.institution,
            type=LotProperty.Type.USER,
        )
        context.update({
            'properties': properties,
            'breadcrumb': [
                (_("Lots"), reverse("dashboard:unassigned")),
                (self.lot.type.name, reverse("lot:tags", args=[self.lot.type.pk])),
                (self.lot.name, reverse("dashboard:lot", args=[self.lot.pk])),
                (_("Properties"), None),
            ],
        })

        return context


class LotEnvironmentalImpactView(DashboardLotMixing, TemplateView):
    template_name = "lot_environmental_impact.html"
    title = _("Environmental Impact")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        device_ids = self.lot.devicelot_set.all().values_list(
            "device_id", flat=True
        ).distinct()
        devices = [Device(id=dev_id) for dev_id in device_ids]
        devices_with_evidence = [
            dev for dev in devices if dev.last_evidence
        ]
        env_impact = self._compute_environmental_impact(devices_with_evidence)
        context.update({
            'impact': env_impact,
            'device_count': len(devices),
            'devices_with_evidence': len(devices_with_evidence),
            'breadcrumb': [
                (_("Lots"), reverse("dashboard:unassigned")),
                (self.lot.type.name, reverse("lot:tags", args=[self.lot.type.pk])),
                (self.lot.name, reverse("dashboard:lot", args=[self.lot.pk])),
                (_("Environmental Impact"), None),
            ],
        })
        return context


    def _compute_environmental_impact(self, devices) -> EnvironmentalImpact:
        env_impact = None
        try:
            algorithm = (
                FactoryEnvironmentImpactAlgorithm
                .run_environmental_impact_calculation()
            )
            if devices:
                env_impact = algorithm.get_lot_environmental_impact(
                    devices
                )
                # Check if there's actual impact data
                if (env_impact and
                        env_impact.kg_CO2e.get('in_use', 0) == 0):
                    env_impact = None
        except Exception as err:
            logger.error(f"Lot Environmental Impact Error: {err}")
            env_impact = None

        return env_impact


class AddLotPropertyView(DashboardView, CreateView):
    template_name = "new_property.html"
    title = _("Properties")
    success_url = reverse_lazy('dashboard:unassigned_devices')
    model = LotProperty
    fields = ("key", "value")

    def form_valid(self, form):
        form.instance.owner = self.request.user.institution
        form.instance.user = self.request.user
        form.instance.lot = self.lot
        form.instance.type = LotProperty.Type.USER
        try:
            response = super().form_valid(form)
            messages.success(self.request, _("Property successfully added."))
            return response
        except IntegrityError:
            messages.error(self.request, _("Property is already defined."))
            return self.form_invalid(form)

    def get_form_kwargs(self):
        pk = self.kwargs.get('pk')
        self.lot = get_object_or_404(Lot, pk=pk, owner=self.request.user.institution)
        self.success_url = reverse_lazy('lot:properties', args=[pk])
        kwargs = super().get_form_kwargs()
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['lot_id'] = self.lot.id
        context["title"] = "{} - {}".format(self.title, self.lot.name)
        context['breadcrumb'] = [
            (_("Lots"), reverse("dashboard:unassigned")),
            (self.lot.type.name, reverse("lot:tags", args=[self.lot.type.pk])),
            (self.lot.name, reverse("dashboard:lot", args=[self.lot.pk])),
            (_("Properties"), reverse("lot:properties", args=[self.lot.pk])),
            (_("New property"), None),
        ]
        return context

    def get_success_url(self):
        return reverse_lazy("lot:properties", args=[self.lot.id])


class UpdateLotPropertyView(DashboardView, UpdateView):
    template_name = "properties.html"
    title = _("Update lot Property")
    model = LotProperty
    fields = ("key", "value")

    def get_form_kwargs(self):
        pk = self.kwargs.get('pk')
        lot_property = get_object_or_404(
            LotProperty,
            pk=pk,
            owner=self.request.user.institution
        )

        if not lot_property:
            raise Http404

        self._lot = lot_property.lot
        self.success_url = reverse_lazy('lot:properties', args=[self._lot.pk])
        kwargs = super().get_form_kwargs()
        kwargs['instance'] = lot_property
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if hasattr(self, '_lot'):
            context['breadcrumb'] = [
                (_("Lots"), reverse("dashboard:unassigned")),
                (self._lot.type.name, reverse("lot:tags", args=[self._lot.type.pk])),
                (self._lot.name, reverse("dashboard:lot", args=[self._lot.pk])),
                (_("Properties"), reverse("lot:properties", args=[self._lot.pk])),
                (_("Update property"), None),
            ]
        return context

    def form_valid(self, form):
        try:
            response = super().form_valid(form)
            messages.success(self.request, _("Property updated successfully."))
            return response
        except IntegrityError:
            messages.error(self.request, _("Property is already defined."))
            return self.form_invalid(form)

    def form_invalid(self, form):
        super().form_invalid(form)
        return redirect(self.get_success_url())


class DeleteLotPropertyView(DashboardView, DeleteView):
    model = LotProperty

    def post(self, request, *args, **kwargs):
        self.pk = kwargs['pk']
        self.object = get_object_or_404(
            self.model,
            pk=self.pk,
            owner=self.request.user.institution
        )
        lot_pk = self.object.lot.pk
        self.object.delete()
        messages.success(self.request, _("Lot property deleted successfully."))
        self.success_url = reverse_lazy('lot:properties', args=[lot_pk])

        # Redirect back to the original URL
        return redirect(self.success_url)


class SubscriptLotView(DashboardLotMixing, SubscriptionEmail, FormView):
    template_name = "subscription.html"
    title = _("Subscriptions")
    form_class = LotSubscriptionForm
    lot = None

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        subscriptor = self.is_shop or self.is_circuit_manager
        if not self.request.user.is_admin and not subscriptor:
            self.subscriptions = []

        context.update({
            'lot': self.lot,
            'subscriptors': self.subscriptions,
            "action": _("Subscribe"),
            'breadcrumb': [
                (_("Lots"), reverse("dashboard:unassigned")),
                (self.lot.type.name, reverse("lot:tags", args=[self.lot.type.pk])),
                (self.lot.name, reverse("dashboard:lot", args=[self.lot.pk])),
                (_("Subscriptions"), None),
            ],
        })
        return context

    def get_form_kwargs(self):
        self.pk = self.kwargs.get('pk')
        self.success_url = reverse_lazy('dashboard:lot', args=[self.pk])
        kwargs = super().get_form_kwargs()
        kwargs["institution"] = self.request.user.institution
        kwargs["lot_pk"] = self.pk
        return kwargs

    def get_lot(self):
        self.lot = get_object_or_404(
            Lot,
            owner=self.request.user.institution,
            id=self.pk
        )

    def form_valid(self, form):
        form.save()
        self.template_subscriptor(form)
        self.send_email(form._user)
        response = super().form_valid(form)
        return response

    def get_success_url(self):
        return reverse_lazy("lot:subscription", args=[self.lot.id])


class UnsubscriptLotView(DashboardView, TemplateView):

    def get(self, *args, **kwargs):
        super().get(*args, **kwargs)
        pk = self.kwargs.get('pk')
        id = self.kwargs.get('id')
        self.success_url = reverse_lazy('lot:subscription', args=[pk])

        self.object = get_object_or_404(
            LotSubscription,
            lot_id=pk,
            id=id
        )

        if self.object.user == self.request.user or self.request.user.is_admin:
            self.object.delete()
            # TODO
            # self.send_email()

        return redirect(self.success_url)


class ParticipantsView(DashboardLotMixing, TemplateView):
    template_name = "participants.html"
    title = _("Participants")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['breadcrumb'] = [
            (_("Lots"), reverse("dashboard:unassigned")),
            (self.lot.type.name, reverse("lot:tags", args=[self.lot.type.pk])),
            (self.lot.name, reverse("dashboard:lot", args=[self.lot.pk])),
            (_("Participants"), None),
        ]
        return context


class DonorMixing(DashboardLotMixing, FormView):
    template_name = "donor.html"
    form_class = AddDonorForm
    lot = None
    donor = None

    def get_form_kwargs(self):
        self.pk = self.kwargs.get('pk')
        self.get_lot()
        self.get_donor()
        cmanager = LotSubscription.objects.filter(
            lot=self.lot,
            type=LotSubscription.Type.CIRCUIT_MANAGER,
            user=self.request.user
        ).first()

        if not self.request.user.is_admin and not cmanager:
            raise Http404

        kwargs = super().get_form_kwargs()
        kwargs["institution"] = self.request.user.institution
        kwargs["lot"] = self.lot
        if self.donor:
            kwargs["initial"] = {"user": self.donor.email}
            kwargs["donor"] = self.donor
            self.success_url = reverse_lazy('lot:add_donor', args=[self.pk])
        else:
            self.success_url = reverse_lazy('lot:del_donor', args=[self.pk])
        return kwargs



    def get_donor(self):
        if not self.lot:
            self.get_lot()

        self.donor = Donor.objects.filter(
            lot=self.lot,
        ).first()


class AddDonorView(DonorMixing, DonorEmail):
    title = _("Add Donor")

    def form_valid(self, form):
        form.save()
        self.send_email(form.donor)
        response = super().form_valid(form)
        return response

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["action"] = _("Add Donor")
        context['breadcrumb'] = [
            (_("Lots"), reverse("dashboard:unassigned")),
            (self.lot.type.name, reverse("lot:tags", args=[self.lot.type.pk])),
            (self.lot.name, reverse("dashboard:lot", args=[self.lot.pk])),
            (_("Add Donor"), None),
        ]
        return context


class DelDonorView(DonorMixing):
    # The page of the lot's donor: its contact, its answers and, from here,
    # removing it.
    title = _("Donor")

    def form_valid(self, form):
        form.remove()
        response = super().form_valid(form)
        return response

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["action"] = _("Remove")
        context['breadcrumb'] = [
            (_("Lots"), reverse("dashboard:unassigned")),
            (self.lot.type.name, reverse("lot:tags", args=[self.lot.type.pk])),
            (self.lot.name, reverse("dashboard:lot", args=[self.lot.pk])),
            (_("Donor"), None),
        ]
        return context


class WebMixing(TemplateView):
    object = None

    def get_object(self):
        if self.object:
            return

        pk = self.kwargs.get('pk')
        id = self.kwargs.get('id')

        self.object = get_object_or_404(
            self.model,
            id=id,
            lot_id=pk
        )

    def get_context_data(self, **kwargs):
        self.get_object()
        context = super().get_context_data(**kwargs)
        context["object"] = self.object
        context["devices"] = self.get_devices()
        return context

    def get_devices(self):
        chids = self.get_chids()

        props = SystemProperty.objects.filter(
            value__in=chids
        ).order_by("-created")

        chids_ordered = []
        for x in props:
            if x.value not in chids_ordered:
                chids_ordered.append(x.value)

        return [Device(id=x, lot=self.object.lot) for x in chids_ordered]


class DonorAnswerMixin(DonorAnswerEmail):
    """What the donor answers about the devices received, and the email to
    who manages the lot: the users subscribed to it and, if the lot comes
    from a donation offer, whoever invited the donor."""

    def notify_donor_answer(self, donor, templates):
        self.donor = donor
        self.lot = donor.lot
        self.email_template_subject, self.email_template, self.email_template_html = templates
        users = {s.user for s in LotSubscription.objects.filter(lot=donor.lot).select_related('user')}
        offer = DonationOffer.objects.filter(lot=donor.lot).select_related('user').first()
        if offer and offer.user:
            users.add(offer.user)
        for user in users:
            self.send_email(user)

    def accept_donor(self, donor):
        donor.reconciliation = timezone.now()
        donor.save()
        logger.info(f"Donor {donor.id} accepted the devices of lot {donor.lot_id}.")
        self.notify_donor_answer(donor, (
            'subscription/incoming_lot_ready_subject.txt',
            'subscription/incoming_lot_ready_email.txt',
            'subscription/incoming_lot_ready_email.html',
        ))


class DonorView(DonorAnswerMixin, WebMixing):
    """The donor web: the devices received, to accept them or to report
    differences with what was offered. No login: the link is the
    credential."""
    template_name = "donor_web.html"
    model = Donor

    def get_chids(self):
        return self.object.lot.devicelot_set.all().values_list(
            "device_id", flat=True
        ).distinct()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if not self.object.reconciliation:
            context.setdefault("form", DonorAnswerForm(instance=self.object))
        return context

    def post(self, request, *args, **kwargs):
        self.get_object()
        donor = self.object
        if donor.reconciliation:
            raise Http404
        differences = "differences" in request.POST
        form = DonorAnswerForm(request.POST, instance=donor, differences=differences)
        if not form.is_valid():
            return self.render_to_response(self.get_context_data(form=form))
        donor = form.save(commit=False)
        if differences:
            donor.differences = timezone.now()
            donor.save()
            logger.info(f"Donor {donor.id} reported differences in lot {donor.lot_id}.")
            self.notify_donor_answer(donor, (
                'donor/differences_subject.txt',
                'donor/differences_email.txt',
                'donor/differences_email.html',
            ))
        elif InstitutionWasteRegistration.is_active(donor.lot.owner):
            # The e-RAEE questions come before accepting.
            donor.save()
            return redirect('eraee:donor_answer', donor.lot_id, donor.id)
        else:
            self.accept_donor(donor)
        return redirect('lot:web_donor', donor.lot_id, donor.id)


class AcceptDonorView(View):
    """Former link to accept: accepting is a form on the donor web now, so
    that opening a link never accepts by itself."""

    def get(self, request, pk, id):
        return redirect('lot:web_donor', pk, id)


class OffersView(AdminWriteView, OfferInvitationEmail, FormView):
    """The donation offers of the organization, and the invitation to a new
    donor: offers are by invitation only, never open to anyone."""

    template_name = "offers.html"
    title = _("Donation offers")
    breadcrumb = [
        (_("Lots"), reverse_lazy("dashboard:unassigned")),
        (_("Donation offers"), None),
    ]
    form_class = OfferInviteForm

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["offers"] = DonationOffer.objects.filter(
            owner=self.request.user.institution
        ).select_related("lot")
        return context

    def form_valid(self, form):
        self.offer = form.save(commit=False)
        self.offer.owner = self.request.user.institution
        self.offer.user = self.request.user
        self.offer.save()
        self.send_email(self.offer)
        logger.info(f"User {self.request.user.id} invited a donor to offer devices (offer {self.offer.id}).")
        if settings.ENABLE_EMAIL:
            messages.success(self.request, _("The invitation has been emailed to %(email)s.") % {"email": self.offer.email})
        else:
            messages.info(self.request, _("This site does not send emails: copy the link and send it to the donor yourself."))
        return redirect("lot:offer", self.offer.id)


class OfferMixin:
    """A donation offer of the user's organization."""

    offer = None

    def get_offer(self):
        if not self.offer:
            self.offer = get_object_or_404(
                DonationOffer,
                id=self.kwargs["id"],
                owner=self.request.user.institution,
            )
        return self.offer


class OfferView(AdminWriteView, OfferMixin, FormView):
    """An offer, the link of its donor page and, while it is open, the
    incoming lot that it becomes if the organization accepts it."""

    template_name = "offer.html"
    title = _("Donation offer")
    form_class = OfferAcceptForm

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["offer"] = self.get_offer()
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["offer"] = self.offer
        context["web_offer"] = self.request.build_absolute_uri(
            reverse("lot:web_offer", args=[self.offer.id])
        )
        context["breadcrumb"] = [
            (_("Lots"), reverse("dashboard:unassigned")),
            (_("Donation offers"), reverse("lot:offers")),
            (str(self.offer), None),
        ]
        return context

    def form_valid(self, form):
        if not self.offer.is_open:
            raise Http404
        lot = self.offer.accept(
            form.cleaned_data["name"], form.cleaned_data["type"], self.request.user
        )
        logger.info(f"User {self.request.user.id} accepted the donation offer {self.offer.id} as lot {lot.id}.")
        messages.success(self.request, _("Offer accepted. The donor is already added to the new lot."))
        return redirect("dashboard:lot", lot.id)


class RejectOfferView(AdminWriteView, OfferMixin, View):

    def post(self, request, *args, **kwargs):
        offer = self.get_offer()
        if not offer.is_open:
            raise Http404
        offer.reject()
        logger.info(f"User {request.user.id} rejected the donation offer {offer.id}.")
        messages.success(request, _("Offer rejected."))
        return redirect("lot:offers")


class DeleteOfferView(AdminWriteView, OfferMixin, View):

    def post(self, request, *args, **kwargs):
        offer = self.get_offer()
        # The offer of a lot is part of the lot's history.
        if offer.status == DonationOffer.Status.ACCEPTED:
            raise Http404
        offer.delete()
        logger.info(f"User {request.user.id} deleted the donation offer {offer.id}.")
        messages.success(request, _("Offer deleted."))
        return redirect("lot:offers")


class SubmitOfferMixin(OfferSubmittedEmail):
    """Marks an offer as sent by the donor and tells who invited it, the
    first time."""

    def submit_offer(self, offer):
        first_time = not offer.submitted
        offer.submit()
        logger.info(f"The donor of offer {offer.id} sent it.")
        if first_time and offer.user:
            self.offer = offer
            self.send_email(offer.user)


class OfferWebView(SubmitOfferMixin, UpdateView):
    """The page where the donor describes its offer. No login: like the
    donor web, the link is the credential."""

    template_name = "offer_web.html"
    model = DonationOffer
    form_class = DonationOfferForm
    pk_url_kwarg = "id"

    def post(self, request, *args, **kwargs):
        if not self.get_object().is_open:
            raise Http404
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        self.object = form.save()
        if InstitutionWasteRegistration.is_active(self.object.owner):
            # Before sending it, the questions to declare it in e-RAEE.
            return redirect("eraee:offer_answer", self.object.id)
        self.submit_offer(self.object)
        return redirect("lot:web_offer", self.object.id)


class BeneficiaryView(DashboardLotMixing, BeneficiaryInterestedEmail, FormView):
    template_name = "beneficiaries.html"
    title = _("Beneficiaries")
    form_class = BeneficiaryForm
    lot = None

    def get_context_data(self, **kwargs):
        self.pk = self.kwargs.get('pk')
        context = super().get_context_data(**kwargs)
        self.get_lot()

        self.is_shop = LotSubscription.objects.filter(
            lot=self.lot,
            user=self.request.user,
            type=LotSubscription.Type.SHOP
        ).first()

        beneficiaries = []
        if self.request.user.is_admin or self.is_shop:
            if self.is_shop:
                beneficiaries = self.is_shop.beneficiary_set.filter(lot=self.lot)
            else:
                beneficiaries = Beneficiary.objects.filter(lot=self.lot)

        devices_to_assign = []
        devices_already_assigned = []
        for device_id in self.request.session.get("devices", []):
            device = Device(id=device_id, owner=self.request.user.institution)
            device.initial()

            d_ben = device.active_beneficiary

            device_info = {
                'id': device_id,
                'shortid': device.shortid,
                'type': device.type or '',
                'icon': get_icon_by_type(device.type),
                'manufacturer': device.manufacturer or '',
                'model': device.model or '',
            }

            if d_ben:
                device_info['beneficiary_email'] = d_ben.email
                device_info['lot_name'] = d_ben.lot.name
                device_info['lot_id'] = d_ben.lot.id

                devices_already_assigned.append(device_info)
            else:
                devices_to_assign.append(device_info)

        table = BeneficiaryTable(beneficiaries)
        table.lot_id = self.lot.id
        RequestConfig(self.request, paginate={'per_page': 25}).configure(table)

        context.update({
            'lot': self.lot,
            'beneficiaries': beneficiaries,
            'table': table,
            "action": _("Add"),
            "devices_to_assign": devices_to_assign,
            "devices_already_assigned": devices_already_assigned,
            'breadcrumb': [
                (_("Lots"), reverse("dashboard:unassigned")),
                (self.lot.type.name, reverse("lot:tags", args=[self.lot.type.pk])),
                (self.lot.name, reverse("dashboard:lot", args=[self.lot.pk])),
                (_("Beneficiaries"), None),
            ],
        })
        return context

    def get_form_kwargs(self):
        self.pk = self.kwargs.get('pk')
        self.success_url = reverse_lazy('lot:beneficiary', args=[self.pk])

        self.is_shop = LotSubscription.objects.filter(
            lot_id=self.pk,
            user=self.request.user,
            type=LotSubscription.Type.SHOP
        ).first()

        kwargs = super().get_form_kwargs()
        kwargs["shop"] = self.is_shop
        kwargs["lot_pk"] = self.pk
        return kwargs

    def get_lot(self):
        if self.lot:
            return

        self.lot = get_object_or_404(
            Lot,
            owner=self.request.user.institution,
            id=self.pk
        )

    def form_valid(self, form):
        devices = self.get_session_devices()
        free_devices = []
        skipped_devices = []

        for x in devices:
            conflict_ben = x.active_beneficiary
            if conflict_ben:
                skipped_devices.append((x, conflict_ben))
            else:
                free_devices.append(x)

        form.devices = free_devices
        form.save()
        self.beneficiary = form.ben

        if free_devices and not skipped_devices:
            messages.success(self.request, _("Beneficiary successfully added and products assigned."))
            self.send_email(form.ben)
            self.send_email_subscriptors()

        elif free_devices and skipped_devices:
            skipped_msgs = ", ".join([f"{getattr(dev, 'shortid', dev.id)[:6].upper()} (taken by {ben.email} in '{ben.lot.name}')" for dev, ben in skipped_devices])
            messages.warning(self.request, _("Beneficiary saved. Assigned {} products, but skipped taken ones: {}").format(len(free_devices), skipped_msgs))
            self.send_email(form.ben)
            self.send_email_subscriptors()

        elif skipped_devices and not free_devices:
            skipped_msgs = ", ".join([f"{getattr(dev, 'shortid', dev.id)[:6].upper()} (taken by {ben.email} in '{ben.lot.name}')" for dev, ben in skipped_devices])
            messages.error(self.request, _("Beneficiary saved, but NO products were assigned because they are actively held by others: {}").format(skipped_msgs))
        else:
            messages.success(self.request, _("Beneficiary successfully added (no products in session)."))
            self.send_email(form.ben)
            self.send_email_subscriptors()

        response = super().form_valid(form)
        return response

    def send_email_subscriptors(self):
        self.email_template_html = 'subscription/interested_beneficiary_email.html'
        self.email_template = 'subscription/interested_beneficiary_email.txt'
        self.email_template_subject = 'subscription/interested_beneficiary_subject.txt'
        self.get_lot()
        for c in self.lot.lotsubscription_set.filter():
            self.send_email(c.user)


class ClearBeneficiaryDevicesView(DashboardLotMixing, View):
    def get(self, request, *args, **kwargs):
        pk = self.kwargs.get("pk")
        device_id = request.GET.get("device_id")
        if device_id:
            devices = request.session.get("devices", [])
            request.session["devices"] = [d for d in devices if d != device_id]
        else:
            request.session["devices"] = []
        return redirect(reverse_lazy("lot:beneficiary", kwargs={"pk": pk}))


class DeleteBeneficiaryView(DashboardView, TemplateView):

    def get(self, *args, **kwargs):
        super().get(*args, **kwargs)
        pk = self.kwargs.get('pk')
        id = self.kwargs.get('id')
        self.success_url = reverse_lazy('lot:beneficiary', args=[pk])

        self.object = get_object_or_404(
            Beneficiary,
            lot_id=pk,
            id=id
        )

        subscriptor = LotSubscription.objects.filter(
            type=LotSubscription.Type.SHOP,
            lot_id=pk,
            user=self.request.user
        ).first()

        if subscriptor or self.request.user.is_admin:
            self.object.delete()
            # TODO
            # self.send_email()

        return redirect(self.success_url)


class ListDevicesBeneficiaryView(DashboardLotMixing, BeneficiaryEmail, FormView):
    template_name = "beneficiaries_devices.html"
    title = _("Beneficiaries")
    lot = None

    def get(self, *args, **kwargs):
        res = super().get(*args, **kwargs)
        if not self.beneficiary.devicebeneficiary_set.first():
            url = reverse_lazy("dashboard:lot", args=[self.beneficiary.lot.id])
            return redirect(url)

        return res

    def get_form_class(self):
        return modelformset_factory(
            DeviceBeneficiary,
            fields=["status"],
            widgets={"status": Select(attrs={"class": "form-select"})},
            labels={"status": ""},
            extra=0
        )

    def get_form(self):
        form_class = self.get_form_class()
        formset = form_class(**self.get_form_kwargs())

        for f in formset:
            f.device = Device(id=f.instance.device_id, owner=self.request.user.institution)
            choices = f.fields['status'].choices
            f.fields['status'].choices = choices[1:]
        return formset

    def get_form_kwargs(self):
        self.pk = self.kwargs.get('pk')
        self.id = self.kwargs.get('id')
        kwargs = super().get_form_kwargs()

        self.success_url = reverse_lazy(
            'lot:devices_beneficiary',
            args=[self.pk, self.id]
        )

        self.beneficiary = get_object_or_404(
            Beneficiary,
            lot_id=self.pk,
            id=self.id
        )

        kwargs["queryset"] = self.beneficiary.devicebeneficiary_set.filter()
        return kwargs

    def get_context_data(self, **kwargs):
        self.pk = self.kwargs.get('pk')
        self.id = self.kwargs.get('id')
        self.get_lot()

        context = super().get_context_data(**kwargs)
        self.is_shop = LotSubscription.objects.filter(
            lot=self.lot,
            user=self.request.user,
            type=LotSubscription.Type.SHOP
        ).first()

        if not self.request.user.is_admin and not self.is_shop:
            raise Http404

        if not self.request.user.is_admin and self.beneficiary.shop != self.is_shop:
            raise Http404

        new_devices = self.request.session.get("devices")
        devices = len(context.get("form", []))
        returned = self.beneficiary.devicebeneficiary_set.filter(
            status=DeviceBeneficiary.Status.RETURNED
        ).first()

        context.update({
            'lot': self.lot,
            'beneficiary': self.beneficiary,
            'new_devices': new_devices,
            'devices': devices,
            'returned': returned,
            'breadcrumb': [
                (_("Lots"), reverse("dashboard:unassigned")),
                (self.lot.type.name, reverse("lot:tags", args=[self.lot.type.pk])),
                (self.lot.name, reverse("dashboard:lot", args=[self.lot.pk])),
                (_("Beneficiaries"), reverse("lot:beneficiary", args=[self.lot.pk])),
                (self.beneficiary.email, None),
            ],
        })

        return context

    def get_lot(self):
        self.lot = get_object_or_404(
            Lot,
            owner=self.request.user.institution,
            id=self.pk
        )

    def get_subscriptors(self):
        return LotSubscription.objects.filter(
            lot=self.lot,
        )

    def form_valid(self, form):
        for sub_form in form.forms:
            if not sub_form.has_changed() or 'status' not in sub_form.changed_data:
                continue

            new_status = sub_form.cleaned_data.get('status')
            if new_status != DeviceBeneficiary.Status.RETURNED:
                f_instance = sub_form.instance

                device = Device(id=f_instance.device_id, owner=self.request.user.institution)
                conflict_beneficiary = device.active_beneficiary
                # check for assignment to other user
                if conflict_beneficiary and conflict_beneficiary != self.beneficiary:
                    try:
                        short_id = f_instance.device_id.split(":")[1][:6].upper()
                    except Exception:
                        short_id = f_instance.device_id

                    messages.error(
                        self.request,
                        _("Cannot change status. Product {} was reassigned to {} in lot '{}' after being returned.").format(
                            short_id, conflict_beneficiary.email, conflict_beneficiary.lot.name
                        )
                    )
                    return redirect(self.success_url)

        form.save()
        response = super().form_valid(form)

        if form.changed_objects:
            changed_count = len(form.changed_objects)
            messages.success(
                self.request,
                _("Successfully updated the status of {} product(s).").format(changed_count)
            )
            devs_confirmed = []
            devs_delivered = []
            for ff in form.changed_objects:
                f = ff[0]
                if f.status == f.Status.CONFIRMED:
                    devs_confirmed.append(f.device_id)
                if f.status == f.Status.DELIVERED:
                    devs_delivered.append(f.device_id)

            if devs_confirmed:
                self.email_template_subject = 'beneficiary/confirmed/subject.txt'
                self.email_template = 'beneficiary/confirmed/email.txt'
                self.email_template_html = 'beneficiary/confirmed/email.html'
                self.send_email(self.beneficiary)

                self.email_template_html = 'subscription/confirmed_beneficiary_email.html'
                self.email_template = 'subscription/confirmed_beneficiary_email.txt'
                self.email_template_subject = 'subscription/confirmed_beneficiary_subject.txt'

                for c in self.get_subscriptors():
                    self.send_email(c.user)

            if devs_delivered:
                self.email_template_subject = 'beneficiary/delivered/subject.txt'
                self.email_template = 'beneficiary/delivered/email.txt'
                self.email_template_html = 'beneficiary/delivered/email.html'
                self.send_email(self.beneficiary)

                self.email_template_subject = 'beneficiary/returned/subject.txt'
                self.email_template = 'beneficiary/returned/email.txt'
                self.email_template_html = 'beneficiary/returned/email.html'
                self.send_email(self.beneficiary)

                self.email_template_html = 'subscription/delivered_beneficiary_email.html'
                self.email_template = 'subscription/delivered_beneficiary_email.txt'
                self.email_template_subject = 'subscription/delivered_beneficiary_subject.txt'

                for c in self.get_subscriptors():
                    self.send_email(c.user)

        return response


class DelDeviceBeneficiaryView(DashboardView, TemplateView):

    def get(self, *args, **kwargs):
        super().get(*args, **kwargs)
        pk = self.kwargs.get('pk')
        id = self.kwargs.get('id')
        dev_id = self.kwargs.get('dev_id')
        self.success_url = reverse_lazy('lot:devices_beneficiary', args=[pk, id])

        subscriptor = LotSubscription.objects.filter(
            type=LotSubscription.Type.SHOP,
            lot_id=pk,
            user=self.request.user
        ).first()

        # dev_id arrives from the URL; match against every alias sharing
        # the same canonical device so stale-root storage also matches.
        aliases = RootAlias.physical_aliases(
            self.request.user.institution, dev_id
        )
        device = DeviceBeneficiary.objects.filter(
            beneficiary_id=id,
            device_id__in=aliases
        ).first()

        if subscriptor or self.request.user.is_admin:
            if device:
                device.delete()
            # TODO
            # self.send_email()

        return redirect(self.success_url)


class AddDevicesBeneficiaryView(DashboardView, NotifyEmail, TemplateView):

    def get(self, *args, **kwargs):
        super().get(*args, **kwargs)
        pk = self.kwargs.get('pk')
        id = self.kwargs.get('id')
        self.success_url = reverse_lazy('lot:devices_beneficiary', args=[pk, id])

        subscriptor = LotSubscription.objects.filter(
            type=LotSubscription.Type.SHOP,
            lot_id=pk,
            user=self.request.user
        ).first()

        self.beneficiary = get_object_or_404(
            Beneficiary,
            lot_id=pk,
            id=id
        )

        if subscriptor or self.request.user.is_admin:
            devices = self.request.session.get("devices", [])
            added_count = 0
            for dev in devices:
                device_obj = Device(id=dev, owner=self.request.user.institution)
                conflict_ben = device_obj.active_beneficiary

                if conflict_ben:
                    try:
                        short_id = dev.split(":")[1][:6].upper()
                    except Exception:
                        short_id = dev

                    messages.error(
                        self.request,
                        _("Product {} cannot be assigned. It is currently actively assigned to {} in lot '{}' and must be RETURNED first.").format(
                            short_id, conflict_ben.email, conflict_ben.lot.name
                        )
                    )
                else:
                    try:
                        self.beneficiary.add(dev)
                        added_count += 1
                    except Exception as e:
                        logger.error(f"Error adding device {dev} to beneficiary {self.beneficiary.email}: {e}")
                        messages.error(self.request, _("Failed to assign a product due to an internal error."))

            if added_count > 0:
                messages.success(self.request, _("{} product(s) successfully assigned to {}.").format(
                    added_count, self.beneficiary.email
                ))
                self.send_email_subscriptors()

            self.request.session["devices"] = []

        return redirect(self.success_url)

    def send_email_subscriptors(self):
        self.email_template_html = 'subscription/interested_beneficiary_email.html'
        self.email_template = 'subscription/interested_beneficiary_email.txt'
        self.email_template_subject = 'subscription/interested_beneficiary_subject.txt'
        pk = self.kwargs.get('pk')
        if not pk:
            return

        subscriptors = LotSubscription.objects.filter(
            lot=self.beneficiary.lot,
        )

        for c in subscriptors:
            self.send_email(c.user)

    def get_email_context(self, user):
        context = super().get_email_context(user)
        context['beneficiary'] = self.beneficiary
        return context


class WebBeneficiaryView(WebMixing, FormView):
    template_name = "beneficiary_web.html"
    model = Beneficiary
    form_class = PlaceReturnDeviceForm

    def get(self, *args, **kwargs):
        res = super().get(*args, **kwargs)
        if not self.object.sign_conditions:
            url = reverse_lazy("lot:agreement_beneficiary", args=[
                self.object.lot.id, self.object.id])
            return redirect(url)

        return res

    def get_chids(self):
        return self.object.devicebeneficiary_set.all().values_list(
            "device_id", flat=True
        ).distinct()

    def get_formset(self):
        self.get_object()
        self.pk = self.kwargs.get('pk')
        self.id = self.kwargs.get('id')
        self.success_url = reverse_lazy(
            'lot:web_beneficiary',
            args=[self.pk, self.id]
        )
        devices = self.object.devicebeneficiary_set.filter(
            status=DeviceBeneficiary.Status.DELIVERED
        )
        self.beneficiary = self.object
        initial_data = []
        for dev in devices:
            initial_data.append(
                {'id': dev.id, 'device_id': dev.device_id, 'returned': False}
            )
        return SelectFormSet(self.request.POST or None, initial=initial_data)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        formset = self.get_formset()

        for f in formset:
            for dev in context.get("devices", []):
                if f.initial.get("device_id") == dev.id:
                    dev.form = f
                    break


        context["formset"] = formset
        context["count_returned"] = len(formset)
        return context

    def form_valid(self, form):
        formset = self.get_formset()

        if formset.is_valid():
            place = form.cleaned_data["place"]
            devices_returned = []
            for f in formset:
                if f.cleaned_data["returned"]:
                    devices_returned.append(f.cleaned_data["id"])

            for dev in self.object.devicebeneficiary_set.filter(id__in=devices_returned):
                dev.returned_place = place
                dev.status = DeviceBeneficiary.Status.RETURNED
                dev.save()

            # TODO
            # self.send_email()

            return super().form_valid(form)

        return self.render_to_response(self.get_context_data(form=form))


class AgreementBeneficiaryView(TemplateView):
    template_name = "beneficiary_agreement.html"

    def get_context_data(self, **kwargs):
        self.pk = self.kwargs.get('pk')
        self.id = self.kwargs.get('id')
        context = super().get_context_data(**kwargs)

        beneficiary = get_object_or_404(
            Beneficiary,
            lot_id=self.pk,
            id=self.id
        )

        context.update({
            'object': beneficiary,
        })
        return context


class AcceptBeneficiaryView(TemplateView, NotifyEmail):
    template_name = "beneficiary_agreement.html"
    email_template_html = 'subscription/accepted_conditions_beneficiary_email.html'
    email_template = 'subscription/accepted_conditions_beneficiary_email.txt'
    email_template_subject = 'subscription/accepted_conditions_beneficiary_subject.txt'

    def get(self, *args, **kwargs):
        super().get(*args, **kwargs)
        pk = self.kwargs.get('pk')
        id = self.kwargs.get('id')
        self.success_url = reverse_lazy('lot:web_beneficiary', args=[pk, id])

        self.object = get_object_or_404(
            Beneficiary,
            id=id,
            lot_id=pk
        )
        self.object.sign_conditions = datetime.datetime.now()
        self.object.save()
        self.beneficiary = self.object
        self.send_email_subscriptors()

        return redirect(self.success_url)

    def send_email_subscriptors(self):

        subscriptors = LotSubscription.objects.filter(
            lot=self.beneficiary.lot,
        )

        for c in subscriptors:
            self.send_email(c.user)

    def get_email_context(self, user):
        context = super().get_email_context(user)
        context['beneficiary'] = self.beneficiary
        return context

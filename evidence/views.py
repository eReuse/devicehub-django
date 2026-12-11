import json
import os

from django.contrib import messages
from django.http import FileResponse, HttpResponse, JsonResponse
from django.shortcuts import Http404, get_object_or_404, redirect
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _
from django.views.generic import DetailView
from django.views.generic.base import TemplateView
from django.views.generic.edit import DeleteView, FormView

from action.models import DeviceLog
from credentials.services import CredentialService
from dashboard.mixins import DashboardView, Http403
from django_tables2 import SingleTableView
from evidence.forms import (
    EraseServerForm,
    ImportForm,
    PhotoForm,
    UploadForm,
    UserAliasForm,
)
from evidence.models import (
    CredentialProperty,
    Evidence,
    RootAlias,
    SystemProperty,
    UserProperty,
)
from evidence.tables import EvidenceTable
from lot.models import DeviceBeneficiary, DeviceLot


class ListEvidencesView(DashboardView, SingleTableView):
    template_name = "evidences.html"
    section = "evidences"
    table_class = EvidenceTable
    title = _("Evidences")
    breadcrumb = [(_("Evidences"), None)]
    help_page = "evidence/#evidence-list"
    paginate_by = 13

    def get_queryset(self):
        return Evidence.get_all(self.request.user)


class UploadView(DashboardView, FormView):
    template_name = "upload.html"
    section = "evidences"
    title = _("Upload Evidence")
    breadcrumb = [(_("Evidences"), reverse_lazy("evidence:list")), (_("Upload"), None)]
    help_page = "evidence/#adding-evidence"
    success_url = reverse_lazy('evidence:list')
    form_class = UploadForm

    def form_valid(self, form):
        form.save(self.request.user)

        if hasattr(form, 'evidences') and form.evidences:
            count = len(form.evidences)
            messages.success(
                self.request,
                _("Successfully processed %(count)d evidence file(s).") % {'count': count}
            )

        if hasattr(form, 'skipped_errors') and form.skipped_errors:
            for error_msg in form.skipped_errors:
                messages.warning(self.request, error_msg)

        return super().form_valid(form)

    def form_invalid(self, form):
        messages.error(self.request, _("Upload failed. Please check the errors below."))
        return super().form_invalid(form)

class ImportView(DashboardView, FormView):
    template_name = "upload.html"
    section = "evidences"
    title = _("Import Evidence")
    breadcrumb = [(_("Evidences"), reverse_lazy("evidence:list")), (_("Import"), None)]
    help_page = "evidence/#preparing-a-spreadsheet"
    success_url = reverse_lazy('evidence:list')
    form_class = ImportForm

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['user'] = self.request.user
        return kwargs

    def form_valid(self, form):
        form.save()
        messages.success(self.request, _("Evidence imported successfully."))
        response = super().form_valid(form)
        return response

    def form_invalid(self, form):
        response = super().form_invalid(form)
        return response


class ImportPhotoView(DashboardView, FormView):
    template_name = "upload.html"
    section = "evidences"
    title = _("Import Photo Evidence")
    breadcrumb = [(_("Evidences"), reverse_lazy("evidence:list")), (_("Photo"), None)]
    help_page = "evidence/#adding-evidence"
    success_url = reverse_lazy('evidence:list')
    form_class = PhotoForm

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['user'] = self.request.user
        return kwargs

    def form_valid(self, form):
        form.save()
        messages.success(self.request, _("Photo evidence uploaded successfully."))
        response = super().form_valid(form)
        return response

    def form_invalid(self, form):
        response = super().form_invalid(form)
        return response


class EvidenceView(DashboardView, FormView):
    template_name = "ev_details.html"
    section = "evidences"
    title = _("Evidences")
    breadcrumb = [(_("Evidences"), reverse_lazy("evidence:list")), (_("Details"), None)]
    help_page = "evidence/#evidence-detail"
    success_url = reverse_lazy('evidence:list')
    form_class = UserAliasForm

    def get_object(self):
        self.pk = self.kwargs['pk']
        self.object = Evidence(self.pk)
        if self.object.owner != self.request.user.institution:
            raise Http403

    def get(self, request, *args, **kwargs):
        self.get_object()
        self.object.get_properties()
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            'object': self.object,
            'form2': EraseServerForm(**self.get_form_erase_kwargs()),
        })
        form = context.get('form')
        confirm_lots = []
        confirm_properties = []
        confirm_beneficiaries = []
        if form and form.instance:
            root_id = form.instance.root
            confirm_lots = [
                dl.lot for dl in DeviceLot.objects.filter(
                    lot__owner=self.request.user.institution,
                    device_id=root_id,
                ).select_related('lot')
            ]
            confirm_properties = list(UserProperty.objects.filter(
                owner=self.request.user.institution,
                device_id=root_id,
                type=UserProperty.Type.USER,
            ))
            confirm_beneficiaries = list(DeviceBeneficiary.objects.filter(
                device_id=root_id,
                beneficiary__lot__owner=self.request.user.institution,
            ).select_related('beneficiary'))

        has_alias = form and form.instance and form.instance.root != form.instance.alias
        context['alias_affected_lots'] = confirm_lots if has_alias else []
        context['alias_affected_user_properties'] = confirm_properties if has_alias else []
        context['alias_affected_beneficiaries'] = confirm_beneficiaries if has_alias else []
        context['confirm_lots'] = confirm_lots
        context['confirm_properties'] = confirm_properties
        context['confirm_beneficiaries'] = confirm_beneficiaries
        return context

    def get_form_erase_kwargs(self):
        self.pk = self.kwargs.get('pk')
        kwargs = super().get_form_kwargs()
        kwargs['uuid'] = self.pk
        kwargs['user'] = self.request.user
        return kwargs

    def get_form_kwargs(self):
        self.pk = self.kwargs.get('pk')
        kwargs = super().get_form_kwargs()
        instance = get_object_or_404(
            SystemProperty,
            uuid=self.pk,
            owner=self.request.user.institution
        )
        kwargs['uuid'] = self.pk
        kwargs['instance'] = instance
        kwargs['user'] = self.request.user
        return kwargs

    def form_valid(self, form):
        form.save()
        response = super().form_valid(form)
        return response

    def form_invalid(self, form):
        for field, errors in form.errors.items():
            for error in errors:
                if field == '__all__':
                    messages.error(self.request, error)
                else:
                    messages.error(self.request, f"{field.title()}: {error}")

        self.get_object()
        return super().form_invalid(form)

    def get_success_url(self):
        success_url = reverse_lazy('evidence:details', args=[self.pk])
        return success_url


class DownloadEvidenceView(DashboardView, TemplateView):

    def get(self, request, *args, **kwargs):
        pk = kwargs['pk']
        evidence = Evidence(pk)
        if evidence.owner != self.request.user.institution:
            raise Http403()

        evidence.get_doc()
        data = json.dumps(evidence.doc)
        response = HttpResponse(data, content_type="application/json")
        response['Content-Disposition'] = 'attachment; filename={}'.format("evidence.json")
        return response


class PhotoEvidenceView(DashboardView, TemplateView):
    """View to serve photo evidence files"""

    def get(self, request, *args, **kwargs):
        from utils.photo_evidence import get_photos_dir

        pk = kwargs['pk']
        evidence = Evidence(pk)
        if evidence.owner != self.request.user.institution:
            raise Http403()

        evidence.get_doc()

        # Check if this is actually a photo evidence
        if not evidence.is_photo_evidence():
            raise Http404("This evidence is not a photo")

        # Get photo data from document
        photo_data = evidence.doc.get('photo')
        if not photo_data:
            raise Http404("Photo data not found")

        # Construct file path
        photo_filename = photo_data.get('name')
        if not photo_filename:
            raise Http404("Photo filename not found")

        photos_dir = get_photos_dir(evidence.owner.name)
        file_path = os.path.join(photos_dir, photo_filename)

        if not os.path.exists(file_path):
            raise Http404("Photo file not found on disk")

        # Serve the file
        response = FileResponse(open(file_path, 'rb'), content_type=photo_data.get('mime_type', 'image/jpeg'))
        return response


class CredentialDetailView(DetailView):
    model = CredentialProperty
    context_object_name = 'credential_prop'
    slug_field = 'uuid'
    slug_url_kwarg = 'uuid'

    def render_to_response(self, context, **response_kwargs):
        """
        Overridden to handle ?format=json for direct downloads.
        """
        if self.request.GET.get('format') == 'json':
            credential_data = self.object.credential or {}

            cred_id = credential_data.get('id', '').split(':')[-1]
            filename = f"credential_{cred_id or self.object.pk}.json"

            response = JsonResponse(credential_data, json_dumps_params={'indent': 2})
            response['Content-Disposition'] = f'attachment; filename="{filename}"'
            return response

        return super().render_to_response(context, **response_kwargs)

    def get_template_names(self):
        obj = self.get_object()
        credential = obj.credential or {}

        subject = credential.get('credentialSubject', {})
        types = credential.get('type', [])

        if isinstance(subject, list):
            return ["traceability_credential.html"]

        if 'facility' in subject or 'DigitalFacilityRecord' in types:
            return ["facility_credential.html"]

        if 'product' in subject or 'DigitalProductPassport' in types:
            return ["dpp_credential.html"]

        return ["credential_base.html"]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        cred_prop = self.get_object()
        credential = cred_prop.credential or {}
        context['credential'] = credential

        #use this credential's institution for searching the idhub instance
        service = CredentialService(institution=cred_prop.owner)
        context[ 'verification_url'] = service.get_full_url(append_path = "/verify")

        return context


class EraseServerView(DashboardView, FormView):
    template_name = "ev_details.html"
    section = "evidences"
    title = _("Evidences")
    breadcrumb = [(_("Evidences"), reverse_lazy("evidence:list")), (_("Details"), None)]
    help_page = "evidence/#erase-server"
    success_url = reverse_lazy('evidence:list')
    form_class = EraseServerForm

    def get(self, request, *args, **kwargs):
        self.pk = kwargs['pk']
        self.object = Evidence(self.pk)
        if self.object.owner != self.request.user.institution:
            raise Http403

        self.object.get_properties()
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            'object': self.object,
        })
        return context

    def get_form_kwargs(self):
        self.pk = self.kwargs.get('pk')
        kwargs = super().get_form_kwargs()
        kwargs['uuid'] = self.pk
        kwargs['user'] = self.request.user
        return kwargs

    def form_valid(self, form):
        form.save(self.request.user)
        response = super().form_valid(form)
        return response

    def form_invalid(self, form):
        response = super().form_invalid(form)
        return response

    def get_success_url(self):
        success_url = reverse_lazy('evidence:details', args=[self.pk])
        return success_url


class DeleteEvidenceAliasView(DashboardView, DeleteView):
    model = SystemProperty

    def get_queryset(self):
        return RootAlias.objects.filter(owner=self.request.user.institution)

    def get(self, request, *args, **kwargs):
        self.object = self.get_object()
        self.snapshot_id = kwargs.get("snapshot_id")

        message = _("<Deleted> Evidence alias: {}").format(self.object.root)
        DeviceLog.objects.create(
            snapshot_uuid=self.snapshot_id,
            event=message,
            user=self.request.user,
            institution=self.request.user.institution
        )
        # Reset to self-reference instead of deleting. Keeping the row
        # preserves the RootAlias catalog invariant (every SP.value has a
        # row) and lets ``set_alias`` migrate any lot/beneficiary
        # membership back to the device's own identity.
        RootAlias.set_alias(
            owner=self.object.owner,
            alias=self.object.alias,
            new_root=self.object.alias,
            user=self.request.user,
        )

        messages.info(self.request, _("Evicende alias deleted successfully."))
        return self.handle_success()

    def post(self, request, *args, **kwargs):
        return self.get(request, *args, **kwargs)

    def handle_success(self):
        return redirect(self.get_success_url())

    def get_success_url(self):
        return self.request.META.get(
            'HTTP_REFERER',
            reverse_lazy('evidence:details', args=[self.snapshot_id])
        )

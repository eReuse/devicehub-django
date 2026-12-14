import json
import logging
import os

from django.contrib import messages
from django.http import FileResponse, HttpResponse, JsonResponse
from django.shortcuts import Http404, get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.utils.cache import patch_cache_control, patch_vary_headers
from django.utils.translation import gettext_lazy as _
from django.views.generic import DetailView
from django.views.generic.base import TemplateView
from django.views.generic.edit import DeleteView, FormView

from action.models import DeviceLog
from credentials.services import CredentialService, unit_passports
from evidence.dpp_presentation import belongs_to_issuer, build_presentation, negotiated_json_type, qr_svg
from dashboard.mixins import DashboardView, Http403
from device.models import Device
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

logger = logging.getLogger(__name__)


class ListEvidencesView(DashboardView, SingleTableView):
    template_name = "evidences.html"
    section = "evidences"
    table_class = EvidenceTable
    title = _("Evidences")
    breadcrumb = [(_("Evidences"), None)]
    paginate_by = 13

    def get_queryset(self):
        return Evidence.get_all(self.request.user)


class UploadView(DashboardView, FormView):
    template_name = "upload.html"
    section = "evidences"
    title = _("Upload Evidence")
    breadcrumb = [(_("Evidences"), reverse_lazy("evidence:list")), (_("Upload"), None)]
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
        Overridden to handle ?format=json for direct downloads, and to answer with the
        credential itself when the client asks for JSON (e.g. Accept: application/ld+json).
        """
        media_type = negotiated_json_type(self.request.headers.get('Accept', ''))
        if media_type and self.request.GET.get('format') != 'json':
            response = JsonResponse(self.object.credential or {}, json_dumps_params={'indent': 2})
            response['Content-Type'] = f"{media_type}; charset=utf-8" if media_type.endswith('json') else media_type
            response['Vary'] = 'Accept'
            return response

        if self.request.GET.get('format') == 'json':
            credential_data = self.object.credential or {}

            cred_id = credential_data.get('id', '').split(':')[-1]
            filename = f"credential_{cred_id or self.object.pk}.json"

            response = JsonResponse(credential_data, json_dumps_params={'indent': 2})
            response['Content-Disposition'] = f'attachment; filename="{filename}"'
            return response

        response = super().render_to_response(context, **response_kwargs)
        patch_vary_headers(response, ['Accept', 'Cookie'])
        if context.get('issuer_view'):
            # this copy shows the serial number: no shared cache may keep it and serve it to the public
            patch_cache_control(response, private=True, no_store=True)
        return response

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
        context[ 'verification_url'] = service.get_full_url(append_path = "/verify", base_url=True)

        is_dpp = self.get_template_names() == ["dpp_credential.html"]
        if is_dpp:
            page_url = self.request.build_absolute_uri(self.request.path)
            context['dpp'] = build_presentation(credential, self.facility_records(cred_prop, credential))
            context['page_url'] = page_url
            context['qr_svg'] = qr_svg(page_url)
            context['newer_passport'] = self.newer_passport(cred_prop)

        context['issuer_view'] = self.issuer_view(cred_prop, with_serial=is_dpp)
        return context

    def newer_passport(self, cred_prop):
        """The latest passport issued afterwards for the same unit, if any: this one is then superseded.
        Worked out from DeviceHub's records, so a signed passport needs no change to show it."""
        if not cred_prop.sysprop_id:
            return None
        try:
            device = Device(id=cred_prop.sysprop.value, owner=cred_prop.owner)
            if not device.last_evidence:
                raise Http404
            newer = unit_passports(cred_prop.owner, device.get_properties()).filter(
                created__gt=cred_prop.created).first()
        except Exception:  # no evidence left for the device, unreadable snapshot...
            logger.warning("Could not look for newer passports of credential %s", cred_prop.uuid)
            return None
        if not newer:
            return None
        return {'url': reverse('evidence:credential_detail', kwargs={'uuid': newer.uuid}), 'date': newer.created}

    def issuer_view(self, cred_prop, with_serial):
        """For users of the issuing institution only: a link back to the device in DeviceHub and, for a
        passport, the item's serial number. Neither is in the credential, so the public page stays the same."""
        if not (cred_prop.sysprop_id and belongs_to_issuer(self.request.user, cred_prop.owner_id)):
            return None
        device_id = cred_prop.sysprop.value
        view = {'device_url': reverse('product:details', args=[device_id])}
        if with_serial:
            try:
                view['serial'] = Device(id=device_id, owner=cred_prop.owner).serial_number or ''
            except Exception:  # no evidence left for the device, unreadable snapshot...
                logger.warning("No serial number for device %s of credential %s", device_id, cred_prop.uuid)
        return view


    def facility_records(self, cred_prop, credential):
        """{facility id: public URL of its Digital Facility Record}, only for a facility of the institution
        that issued this passport (its latest DFR), so that another institution cannot claim it."""
        subject = credential.get('credentialSubject') or {}
        facility_id = (subject.get('producedAtFacility') or {}).get('id') if isinstance(subject, dict) else None
        dfr = cred_prop.owner.latest_facility_credential if facility_id and cred_prop.owner_id else None
        if not dfr:
            return {}
        dfr_subject = (dfr.credential or {}).get('credentialSubject') or {}
        dfr_subject = dfr_subject.get('facility', dfr_subject)
        if facility_id not in (dfr_subject.get('id'), cred_prop.owner.facility_id_uri):
            return {}
        return {facility_id: self.request.build_absolute_uri(
            reverse('evidence:credential_detail', kwargs={'uuid': dfr.uuid}))}


class EraseServerView(DashboardView, FormView):
    template_name = "ev_details.html"
    section = "evidences"
    title = _("Evidences")
    breadcrumb = [(_("Evidences"), reverse_lazy("evidence:list")), (_("Details"), None)]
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

from django.urls import resolve
from django.conf import settings
from django.shortcuts import get_object_or_404, redirect
from django.utils.translation import gettext_lazy as _
from django.core.exceptions import PermissionDenied
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic.base import TemplateView
from device.models import Device, DeviceType
from evidence.models import SystemProperty, RootAlias
from lot.models import LotTag
from dashboard.sidebar import build_sidebar, find_path
from dashboard.sidebar import breadcrumb as sidebar_breadcrumb
from action.models import StateDefinition
from dashboard.help import help_url
from dashboard.tables import DeviceTable
from django_tables2 import RequestConfig
from django.utils.dateparse import parse_datetime


UNASSIGNED_COUNT_SESSION_KEY = "unassigned_count"


class Http403(PermissionDenied):
    status_code = 403
    default_detail = _('Permission denied. User is not authenticated')
    default_code = 'forbidden'

    def __init__(self, details=None, code=None):
        if details is not None:
            self.detail = details or self.default_detail
        if code is not None:
            self.code = code or self.default_code


class DashboardView(LoginRequiredMixin):
    login_url = "/login/"
    template_name = "dashboard.html"
    # Crumbs of the view after those of its sidebar entry, as (label, link)
    # pairs; the link can be None. A view outside the sidebar gives all of
    # them.
    breadcrumb = None
    # Empty for the page of a sidebar entry, which takes the entry's label.
    title = ""
    subtitle = ""
    # Key of the sidebar entry the view belongs to, e.g. "admin.states" (see
    # dashboard.sidebar). It marks the entry as active and gives the first
    # crumbs and the default title.
    sidebar_entry = ""
    # Page of the help site for this view, e.g. "admin/#states". Empty means
    # there is no contextual help link for the view.
    help_page = ""

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        lot_tags = LotTag.objects.filter(
            owner=self.request.user.institution,
        ).order_by('order')
        states = self.get_sidebar_states()
        sidebar_entry = self.get_sidebar_entry()
        path = find_path(
            build_sidebar(self.request.user, lot_tags, states), sidebar_entry)
        breadcrumb = self.get_breadcrumb()
        if path:
            breadcrumb = sidebar_breadcrumb(path, breadcrumb)
        context.update({
            "commit_id": settings.COMMIT,
            'title': self.title or (path[-1].label if path else ""),
            'subtitle': self.subtitle,
            'breadcrumb': breadcrumb,
            # 'icon': self.icon,
            'sidebar_entry': sidebar_entry,
            'help_url': help_url(self.help_page) if self.help_page else "",
            'help_home_url': help_url(),
            'path': resolve(self.request.path).view_name,
            'user': self.request.user,
            'lot_tags': lot_tags,
            'sidebar_states': states,
            'unassigned_count': self.get_unassigned_count()
        })
        return context

    def get_sidebar_entry(self):
        return self.sidebar_entry

    def get_breadcrumb(self):
        """Crumbs of the view after those of its sidebar entry."""
        return self.breadcrumb

    def get_sidebar_states(self):
        """The states of the institution with how many products each has."""
        institution = self.request.user.institution
        counts = StateDefinition.product_counts(institution)
        return [
            (definition, counts.get(definition.id, 0))
            for definition in StateDefinition.objects.filter(
                institution=institution).order_by("order")
        ]

    def get_unassigned_count(self):
        """Inbox badge value, held in the user's session.

        The sidebar renders on every view but computing this means scanning the
        institution's whole slice of ProductCache, so it is only calculated on
        a session miss. The Inbox and Overview views call set_unassigned_count()
        with the total they already compute for themselves, which keeps the
        badge fresh at no extra query cost.
        """
        count = self.request.session.get(UNASSIGNED_COUNT_SESSION_KEY)
        if count is None:
            count = Device.count_unassigned(self.request.user.institution)
            self.request.session[UNASSIGNED_COUNT_SESSION_KEY] = count
        return count

    def set_unassigned_count(self, count):
        self.request.session[UNASSIGNED_COUNT_SESSION_KEY] = count

    def get_session_devices(self):
        dev_ids = self.request.session.pop("devices", [])

        self._devices = []

        custom_ids = [d for d in dev_ids if d.startswith("custom_id:")]
        regular_ids = [d for d in dev_ids if not d.startswith("custom_id:")]

        if custom_ids:
            root_aliases = RootAlias.objects.filter(
                root__in=custom_ids,
                owner=self.request.user.institution
            ).order_by("-updated")
            seen_roots = set()
            for ra in root_aliases:
                if ra.root not in seen_roots:
                    seen_roots.add(ra.root)
                    regular_ids.append(ra.alias)

        dev_ids_list = SystemProperty.objects.filter(value__in=regular_ids)
        dev_org = dev_ids_list.filter(owner=self.request.user.institution)
        dev_org_set = set(x.value for x in dev_org)
        for x in dev_org_set:
            self._devices.append(Device(id=x))
        return self._devices


class DetailsMixin(DashboardView, TemplateView):

    def get(self, request, *args, **kwargs):
        self.pk = kwargs['pk']
        self.object = get_object_or_404(
            self.model,
            pk=self.pk,
            owner=self.request.user.institution
        )
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            'object': self.object,
        })
        return context


class InventaryMixin(DashboardView, TemplateView):

    def get_all_device_ids(self):
        """Override in view subclasses to return all device IDs for the current context."""
        return []

    def post(self, request, *args, **kwargs):
        post = dict(self.request.POST)
        url = post.get("url")

        if url:
            select_all_pages = post.get("select_all_pages", ["false"])[0].lower() == "true"

            if select_all_pages:
                all_ids = self.get_all_device_ids()
                self.request.session["devices"] = all_ids
            else:
                dev_ids = post.get("devices", [])
                self.request.session["devices"] = dev_ids

            try:
                resource = resolve(url[0])
                if resource:
                    if resource.url_name == "bulk_change_state":
                        return resource.func(request, *resource.args, **resource.kwargs)
                    return redirect(url[0])
            except Exception:
                pass
        return super().get(request, *args, **kwargs)


class DeviceTableMixin():
    """Mixin to handle django-tables2 dict-based tables for Devices"""
    paginate_by = 10
    paginate_choices = [10, 20, 50, 100, 0]
    table_order_by = None

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        return self.configure_table(context)

    def build_table_row(self, device):
        current_state = device.get_current_state()

        return {
            'id': device.pk,
            'link_pk': device.link_pk,
            'shortid': device.shortid,
            'type': device.type,
            'manufacturer': getattr(device, 'manufacturer', ''),
            'model': getattr(device, 'model', ''),
            'version': getattr(device, 'version', ''),
            'cpu': getattr(device, 'cpu', ''),
            'current_state': current_state.state if current_state else '--',
            'status_beneficiary': getattr(device,'status_beneficiary', ''),
            'last_updated': parse_datetime(device.updated) if device.updated else "--"
        }

    def build_table_data(self, devices):
        return [self.build_table_row(device) for device in devices]

    def get_devices(self, user, offset=0, limit=None):
        raise NotImplementedError

    def configure_table(self, context):
        """Configure and add table to context"""
        limit = int(self.request.GET.get('limit', self.paginate_by))
        page = int(self.request.GET.get('page', 1))
        offset = (page - 1) * limit

        devices, count = self.get_devices(self.request.user, offset, limit)
        total_pages = (count + limit - 1) // limit if limit != 0 else 1

        table_data = self.build_table_data(devices)
        kwargs = {
            'exclude': ('status_beneficiary',),
            'type_display': DeviceType.display_map(self.request.user.institution),
        }
        if self.table_order_by is not None:
            kwargs['order_by'] = self.table_order_by
        table = DeviceTable(table_data, **kwargs)
        if limit != 0:
            RequestConfig(self.request, paginate={'page': page, 'per_page': limit}).configure(table)
        else:
            RequestConfig(self.request, paginate=False).configure(table)

        state_definitions = StateDefinition.objects.filter(
            institution=self.request.user.institution
        ).order_by('order')

        context.update({
            'table': table,
            'count': count,
            'limit': limit,
            'page': page,
            'total_pages': total_pages,
            'paginate_choices': self.paginate_choices,
            "state_definitions": state_definitions
        })
        return context

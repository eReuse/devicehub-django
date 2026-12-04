from django import forms
from django.utils.translation import gettext_lazy as _

from user.models import User

from eraee.models import (
    DeviceTypeWasteMapping,
    DonorWasteDeclaration,
    InstitutionWasteRegistration,
    LotWasteMovement,
    WasteCatalogEntry,
)

Catalog = WasteCatalogEntry.Catalog


class CatalogSelect(forms.Select):
    """A select whose options carry the household/professional use of each
    code (``data-use``), so the page can hide codes of the other use."""

    def __init__(self, *args, uses=None, **kwargs):
        self.uses = uses or {}
        super().__init__(*args, **kwargs)

    def create_option(self, name, value, *args, **kwargs):
        option = super().create_option(name, value, *args, **kwargs)
        use = self.uses.get(value)
        if use:
            option['attrs']['data-use'] = use
        return option


def catalog_field(catalog, label, required=False, help_text='', use=None,
                  parent_code=None, with_uses=False, cache=None):
    """A select of the active codes of ``catalog``.

    ``cache`` (a dict) lets a page with many forms read each catalog once.
    """
    key = (catalog, use, parent_code)
    if cache is not None and key in cache:
        entries = cache[key]
    else:
        entries = list(WasteCatalogEntry.entries(catalog, use=use, parent_code=parent_code))
        if cache is not None:
            cache[key] = entries
    choices = [('', '---------')] + [(e.code, str(e)) for e in entries]
    uses = {e.code: e.use for e in entries} if with_uses else {}
    return forms.ChoiceField(
        label=label, required=required, help_text=help_text, choices=choices,
        widget=CatalogSelect(uses=uses, attrs={'class': 'form-select'}),
    )


class InstitutionWasteRegistrationForm(forms.ModelForm):
    class Meta:
        model = InstitutionWasteRegistration
        fields = [
            'enabled', 'nima', 'registration_number', 'registration_type',
            'center_type', 'ccaa_code', 'province_code', 'municipality_code',
            'default_entry_operation', 'declarants',
        ]
        widgets = {
            'declarants': forms.CheckboxSelectMultiple,
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        meta = InstitutionWasteRegistration._meta
        for name, catalog in InstitutionWasteRegistration.CATALOG_FIELDS.items():
            model_field = meta.get_field(name)
            parent = None
            if name == 'municipality_code':
                # ~8000 municipalities: only offer those of the province. The
                # page reloads the list when the province changes.
                parent = self.data.get(self.add_prefix('province_code')) \
                    or self.initial.get('province_code') \
                    or getattr(self.instance, 'province_code', '') \
                    or '-'
            self.fields[name] = catalog_field(
                catalog, model_field.verbose_name,
                help_text=model_field.help_text, parent_code=parent,
            )
        self.fields['municipality_code'].widget.attrs['data-catalog-url'] = 'municipality'
        # Admins can always declare: offer the other active users of the
        # organization.
        self.fields['declarants'].queryset = User.objects.filter(
            institution=self.instance.institution, is_active=True, is_admin=False,
        ).order_by('email')


class DeviceTypeWasteMappingForm(forms.ModelForm):
    class Meta:
        model = DeviceTypeWasteMapping
        # Same order as the columns of the table.
        fields = [
            'use', 'ler_raee', 'eraee_device_type', 'default_unit_weight_kg',
            'reuse_product', 'treatment_group',
        ]
        widgets = {
            'use': forms.Select(attrs={'class': 'form-select form-select-sm use-select'}),
            'default_unit_weight_kg': forms.NumberInput(
                attrs={'class': 'form-control form-control-sm', 'step': '0.001', 'min': '0'}),
        }

    def __init__(self, *args, catalog_cache=None, **kwargs):
        super().__init__(*args, **kwargs)
        meta = DeviceTypeWasteMapping._meta
        for name, catalog in DeviceTypeWasteMapping.CATALOG_FIELDS.items():
            model_field = meta.get_field(name)
            self.fields[name] = catalog_field(
                catalog, model_field.verbose_name, help_text=model_field.help_text,
                with_uses=name in ('ler_raee', 'reuse_product'),
                cache=catalog_cache,
            )
            self.fields[name].widget.attrs['class'] = 'form-select form-select-sm'
        # Rendered as a table: the column header is the label.
        for name, field in self.fields.items():
            field.widget.attrs['aria-label'] = field.label

    def is_empty(self):
        """Nothing filled in: a product type the organization does not map."""
        return not any(self.cleaned_data.get(f) not in (None, '') for f in self.Meta.fields)


class DonorWasteDeclarationForm(forms.ModelForm):
    """The questions to the donor of an incoming lot. The organization uses
    the same form to correct the answers."""

    class Meta:
        model = DonorWasteDeclaration
        fields = [
            'handover', 'data_erasure', 'nif', 'name', 'depositor_type',
            'province_code', 'estimated_units', 'estimated_weight_kg',
        ]
        widgets = {
            'handover': forms.RadioSelect,
            'data_erasure': forms.RadioSelect,
            'estimated_weight_kg': forms.NumberInput(attrs={'step': '0.1', 'min': '0'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        meta = DonorWasteDeclaration._meta
        for name, catalog in DonorWasteDeclaration.CATALOG_FIELDS.items():
            model_field = meta.get_field(name)
            self.fields[name] = catalog_field(
                catalog, model_field.verbose_name, help_text=model_field.help_text,
            )
        # A radio list with no "---------" option: the donor has to choose.
        for name in ('handover', 'data_erasure'):
            self.fields[name].choices = [
                c for c in self.fields[name].choices if c[0] != '']


class LotWasteMovementForm(forms.ModelForm):
    """The e-RAEE details of a lot that comes in or leaves. Some fields only
    apply to entries or to exits: the page shows those of the direction."""

    class Meta:
        model = LotWasteMovement
        fields = [
            'direction', 'is_waste', 'date', 'operation',
            'depositor_type', 'destination_type', 'destination_operation',
            'counterparty_nif', 'counterparty_name', 'counterparty_nima',
            'counterparty_registration_number', 'counterparty_registration_type',
            'counterparty_province_code', 'counterparty_municipality_code',
            'counterparty_address',
            'transporter_nif', 'transporter_name', 'transporter_nima',
            'transporter_registration_number', 'transporter_registration_type',
            'di_identifier', 'delivery_notes', 'measured_weight_kg',
            'eraee_reference', 'observations',
        ]
        widgets = {
            'direction': forms.RadioSelect,
            'date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'measured_weight_kg': forms.NumberInput(attrs={'step': '0.1', 'min': '0'}),
            'observations': forms.Textarea(attrs={'rows': 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        meta = LotWasteMovement._meta
        cache = {}
        for name, catalog in LotWasteMovement.CATALOG_FIELDS.items():
            model_field = meta.get_field(name)
            parent = None
            if name == 'counterparty_municipality_code':
                # Only the municipalities of the province, as in the registration.
                parent = self.data.get(self.add_prefix('counterparty_province_code')) \
                    or self.initial.get('counterparty_province_code') \
                    or self.instance.counterparty_province_code \
                    or '-'
            self.fields[name] = catalog_field(
                catalog, model_field.verbose_name, help_text=model_field.help_text,
                parent_code=parent, cache=cache,
            )
        self.fields['direction'].choices = [
            c for c in self.fields['direction'].choices if c[0] != '']

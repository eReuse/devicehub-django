"""Data needed to declare WEEE (RAEE) movements on MITECO's e-RAEE platform.

Everything here is Spain-specific, so it lives in 1-to-1 tables next to the
international models (``Institution``, ``DeviceType``) instead of adding
columns to them. Codes are stored as plain strings, exactly as the e-RAEE web
service expects them, and validated against ``WasteCatalogEntry``: reloading a
catalog never cascades into the data that uses it.
"""

import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils.translation import gettext_lazy as _

from device.models import DeviceType
from lot.models import DonationOffer, Donor, Lot
from user.models import Institution, User


class Use(models.TextChoices):
    HOUSEHOLD = 'D', _('Household')
    PROFESSIONAL = 'P', _('Professional')


class WasteCatalogEntry(models.Model):
    """One value of one of the catalogs of the e-RAEE web service.

    Loaded from ``eraee/catalogs/*.csv`` with ``manage.py load_eraee_catalogs``.
    The CSVs come from the XSD schemas the service publishes (see
    ``script-utils/eraee_catalogs_from_xsd.py``).
    """

    class Catalog(models.TextChoices):
        CCAA = 'ccaa', _('Autonomous community')
        PROVINCE = 'province', _('Province')
        MUNICIPALITY = 'municipality', _('Municipality')
        REGISTRATION_TYPE = 'registration_type', _('Registration type')
        CENTER_TYPE = 'center_type', _('Facility type')
        OPERATION = 'operation', _('Operation')
        LER_RAEE = 'ler_raee', _('LER-RAEE code')
        DEVICE_TYPE = 'device_type', _('e-RAEE appliance type')
        TREATMENT_GROUP = 'treatment_group', _('Treatment group')
        REUSE_PRODUCT = 'reuse_product', _('Reused product')
        DEPOSITOR_TYPE = 'depositor_type', _('Depositor type')
        BRAND = 'brand', _('Brand')

    catalog = models.CharField(max_length=32, choices=Catalog.choices)
    code = models.CharField(max_length=16)
    label = models.CharField(max_length=500)
    # Province of a municipality.
    parent_code = models.CharField(max_length=16, blank=True, default='')
    # Household or professional, for the catalogs that imply one.
    use = models.CharField(max_length=1, choices=Use.choices, blank=True, default='')
    source = models.CharField(max_length=255, blank=True, default='')
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ['catalog', 'code']
        constraints = [
            models.UniqueConstraint(fields=['catalog', 'code'], name='unique_waste_catalog_code'),
        ]

    def __str__(self):
        return f"{self.code} · {self.label}"

    @classmethod
    def entries(cls, catalog, use=None, parent_code=None):
        qs = cls.objects.filter(catalog=catalog, active=True)
        if use:
            qs = qs.filter(use=use)
        if parent_code:
            qs = qs.filter(parent_code=parent_code)
        return qs

    @classmethod
    def choices(cls, catalog, use=None, parent_code=None, blank=True):
        options = [(e.code, str(e)) for e in cls.entries(catalog, use, parent_code)]
        return ([('', '---------')] if blank else []) + options

    @classmethod
    def get(cls, catalog, code):
        return cls.objects.filter(catalog=catalog, code=code, active=True).first()

    @classmethod
    def is_valid(cls, catalog, code):
        return cls.objects.filter(catalog=catalog, code=code, active=True).exists()


nima_validator = RegexValidator(
    r'^(0[1-9]|[1-4][0-9]|5[0-2]|00)\d{8}$',
    _("A NIMA has 10 digits: the 2-digit province code and 8 more."),
)

# Standard RPGR registration number: CCAA code + registration type + 12 digits.
# Some regions still use free-form numbers, which e-RAEE also accepts.
STANDARD_REGISTRATION_NUMBER = re.compile(r'^(\d{2})([A-Z]\d{2}|SIR|SCR)(\d{12})$')


class InstitutionWasteRegistration(models.Model):
    """How the organization is registered as a waste manager in Spain."""

    institution = models.OneToOneField(
        Institution, on_delete=models.CASCADE, related_name='waste_registration',
    )
    enabled = models.BooleanField(
        _("Use e-RAEE"),
        default=False,
        help_text=_("Show the e-RAEE tools to the users of this organization."),
    )
    nima = models.CharField(
        _("NIMA"),
        max_length=10, blank=True, default='', validators=[nima_validator],
        help_text=_("Environmental identification number of the facility (10 digits)."),
    )
    registration_number = models.CharField(
        _("Registration number"),
        max_length=50, blank=True, default='',
        help_text=_("Number in the Waste Production and Management Register (RPGR), "
                    "e.g. 09G04000000000000."),
    )
    registration_type = models.CharField(
        _("Registration type"), max_length=3, blank=True, default='',
        help_text=_("Type of the RPGR registration, e.g. G04."),
    )
    center_type = models.CharField(
        _("Facility type"), max_length=2, blank=True, default='04',
        help_text=_("How e-RAEE classifies the facility. Preparation for reuse "
                    "centres are treatment managers (04)."),
    )
    ccaa_code = models.CharField(_("Autonomous community"), max_length=2, blank=True, default='')
    province_code = models.CharField(_("Province"), max_length=2, blank=True, default='')
    municipality_code = models.CharField(_("Municipality"), max_length=6, blank=True, default='')
    default_entry_operation = models.CharField(
        _("Default operation for entries"), max_length=5, blank=True, default='R1401',
        help_text=_("Operation the facility applies to what comes in. R1401 is "
                    "preparation for reuse."),
    )
    # Admins can always declare; these users too.
    declarants = models.ManyToManyField(
        User, blank=True, related_name='eraee_registrations',
        verbose_name=_("Users authorized to declare"),
        help_text=_("Besides the admins, who can prepare, correct and send e-RAEE "
                    "declarations, including the answers of donors."),
    )
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    CATALOG_FIELDS = {
        'registration_type': WasteCatalogEntry.Catalog.REGISTRATION_TYPE,
        'center_type': WasteCatalogEntry.Catalog.CENTER_TYPE,
        'ccaa_code': WasteCatalogEntry.Catalog.CCAA,
        'province_code': WasteCatalogEntry.Catalog.PROVINCE,
        'municipality_code': WasteCatalogEntry.Catalog.MUNICIPALITY,
        'default_entry_operation': WasteCatalogEntry.Catalog.OPERATION,
    }

    REQUIRED_FIELDS = (
        'nima', 'registration_number', 'registration_type', 'center_type',
        'ccaa_code', 'province_code', 'municipality_code', 'default_entry_operation',
    )

    def __str__(self):
        return f"{self.institution.name} - {self.nima or '?'}"

    def clean(self):
        errors = {}
        for field, catalog in self.CATALOG_FIELDS.items():
            value = getattr(self, field)
            if value and not WasteCatalogEntry.is_valid(catalog, value):
                errors[field] = _("Not a valid e-RAEE code.")

        if self.municipality_code and self.province_code and \
                not self.municipality_code.startswith(self.province_code):
            errors['municipality_code'] = _("The municipality is not in the selected province.")

        if self.nima and self.province_code and \
                self.nima[:2] not in (self.province_code, '00'):
            errors['nima'] = _("A NIMA starts with the code of the province of the facility.")

        m = STANDARD_REGISTRATION_NUMBER.match(self.registration_number)
        if m:
            ccaa, reg_type, _digits = m.groups()
            if self.ccaa_code and ccaa != self.ccaa_code:
                errors['registration_number'] = _(
                    "The registration number starts with the code of another "
                    "autonomous community.")
            elif self.registration_type and reg_type != self.registration_type:
                errors['registration_number'] = _(
                    "The registration number is for another registration type.")

        if self.enabled:
            for field in self.REQUIRED_FIELDS:
                if not getattr(self, field) and field not in errors:
                    errors[field] = _("Required to use e-RAEE.")

        if errors:
            raise ValidationError(errors)

    @classmethod
    def is_active(cls, institution):
        """The organization uses e-RAEE: its registration is enabled (and so
        complete) and e-RAEE is on in this instance."""
        return settings.ERAEE_ENABLED and cls.objects.filter(
            institution=institution, enabled=True).exists()

    @classmethod
    def can_declare(cls, user):
        """The user may prepare and send e-RAEE declarations for its
        organization: an admin, or a user the admins authorized."""
        if not user.is_authenticated or not cls.is_active(user.institution):
            return False
        return user.is_admin or cls.objects.filter(
            institution=user.institution, declarants=user).exists()

    def missing(self):
        """What still prevents declaring to e-RAEE, as human-readable strings."""
        problems = []
        institution = self.institution
        if institution.country != 'ES':
            problems.append(_("The country of the organization must be Spain (ES)."))
        if not institution.registered_id:
            problems.append(_("The organization has no tax ID (NIF)."))
        for field in self.REQUIRED_FIELDS:
            if not getattr(self, field):
                problems.append(self._meta.get_field(field).verbose_name)
        return problems


class DeviceTypeWasteMapping(models.Model):
    """What one of the organization's product types is for e-RAEE."""

    device_type = models.OneToOneField(
        DeviceType, on_delete=models.CASCADE, related_name='waste_mapping',
    )
    ler_raee = models.CharField(
        _("LER-RAEE code"), max_length=8, blank=True, default='',
        help_text=_("Waste code of the appliance when it comes in."),
    )
    eraee_device_type = models.CharField(
        _("e-RAEE appliance type"), max_length=3, blank=True, default='',
    )
    use = models.CharField(
        _("Use"), max_length=1, choices=Use.choices, blank=True, default='',
    )
    treatment_group = models.CharField(
        _("Treatment group"), max_length=2, blank=True, default='',
        help_text=_("For appliances that leave to a recycler."),
    )
    reuse_product = models.CharField(
        _("Reused product"), max_length=5, blank=True, default='',
        help_text=_("For appliances that leave prepared for reuse."),
    )
    default_unit_weight_kg = models.DecimalField(
        _("Default weight per unit (kg)"),
        max_digits=8, decimal_places=3, null=True, blank=True,
        validators=[MinValueValidator(0)],
        help_text=_("Used when the weight of a product is not known."),
    )
    updated = models.DateTimeField(auto_now=True)

    CATALOG_FIELDS = {
        'ler_raee': WasteCatalogEntry.Catalog.LER_RAEE,
        'eraee_device_type': WasteCatalogEntry.Catalog.DEVICE_TYPE,
        'treatment_group': WasteCatalogEntry.Catalog.TREATMENT_GROUP,
        'reuse_product': WasteCatalogEntry.Catalog.REUSE_PRODUCT,
    }

    def __str__(self):
        return f"{self.device_type} -> {self.ler_raee or '?'}"

    def clean(self):
        errors = {}
        for field, catalog in self.CATALOG_FIELDS.items():
            value = getattr(self, field)
            if value and not WasteCatalogEntry.is_valid(catalog, value):
                errors[field] = _("Not a valid e-RAEE code.")

        # e-RAEE rejects an appliance type without a use and the other way
        # round (errors 1000000041 and 1000000042).
        if bool(self.eraee_device_type) != bool(self.use):
            missing = 'use' if self.eraee_device_type else 'eraee_device_type'
            errors.setdefault(missing, _("Appliance type and use go together: fill in both or neither."))

        # The LER-RAEE code and the reused product are household or
        # professional; they must agree with the use.
        if self.use:
            for field in ('ler_raee', 'reuse_product'):
                entry = WasteCatalogEntry.get(self.CATALOG_FIELDS[field], getattr(self, field))
                if entry and entry.use and entry.use != self.use and field not in errors:
                    errors[field] = _("This code is for %(use)s use.") % {
                        'use': entry.get_use_display().lower()}

        if errors:
            raise ValidationError(errors)

    @property
    def is_complete(self):
        return bool(self.ler_raee and self.eraee_device_type and self.use
                    and self.default_unit_weight_kg is not None)


class DonorWasteDeclaration(models.Model):
    """What the donor of an incoming lot says about how it hands it over.

    The donor answers when it sends a donation offer, or on the donor web
    page before accepting the lot; the organization can correct it
    afterwards. The answers to an offer pass to the donor of its lot when
    the offer is accepted. Handover and data erasure are not
    specific to Spain, but they live here while only e-RAEE uses them.
    """

    class Handover(models.TextChoices):
        PRODUCT = 'product', _('As products, to be reused')
        WASTE = 'waste', _('As waste (WEEE)')

    class DataErasure(models.TextChoices):
        CERTIFIED = 'certified', _('Already erased, with an erasure certificate')
        ERASED = 'erased', _('Already erased, without a certificate')
        RECEIVER = 'receiver', _('Not erased: the receiver has to erase them')

    donor = models.OneToOneField(
        Donor, on_delete=models.CASCADE, null=True, blank=True,
        related_name='waste_declaration',
    )
    offer = models.OneToOneField(
        DonationOffer, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='waste_declaration',
    )
    handover = models.CharField(
        _("How are the devices handed over?"), max_length=8, choices=Handover.choices,
    )
    data_erasure = models.CharField(
        _("Has the data on the devices been erased?"), max_length=10,
        choices=DataErasure.choices,
    )
    nif = models.CharField(_("Tax ID (NIF)"), max_length=20, blank=True, default='')
    name = models.CharField(_("Legal name"), max_length=255, blank=True, default='')
    depositor_type = models.CharField(
        _("Depositor type"), max_length=2, blank=True, default='',
        help_text=_("A company that hands over its own equipment is usually a "
                    "producer of professional WEEE (05)."),
    )
    province_code = models.CharField(_("Province"), max_length=2, blank=True, default='')
    estimated_units = models.PositiveIntegerField(
        _("Approximate number of devices"), null=True, blank=True,
    )
    estimated_weight_kg = models.DecimalField(
        _("Approximate total weight (kg)"),
        max_digits=10, decimal_places=3, null=True, blank=True,
        validators=[MinValueValidator(0)],
    )
    # When the donor answered on the donor web page. Empty if the
    # organization filled it in.
    answered_at = models.DateTimeField(_("Answered by the donor"), null=True, blank=True)
    updated = models.DateTimeField(auto_now=True)

    CATALOG_FIELDS = {
        'depositor_type': WasteCatalogEntry.Catalog.DEPOSITOR_TYPE,
        'province_code': WasteCatalogEntry.Catalog.PROVINCE,
    }

    WASTE_FIELDS = ('nif', 'name', 'depositor_type', 'province_code')

    def __str__(self):
        email = self.donor.email if self.donor else self.offer.email
        return f"{email} - {self.handover}"

    @property
    def is_waste(self):
        return self.handover == self.Handover.WASTE

    @property
    def depositor_type_entry(self):
        return WasteCatalogEntry.get(self.CATALOG_FIELDS['depositor_type'], self.depositor_type)

    @property
    def province_entry(self):
        return WasteCatalogEntry.get(self.CATALOG_FIELDS['province_code'], self.province_code)

    def clean(self):
        errors = {}
        self.nif = self.nif.strip().upper()
        for field, catalog in self.CATALOG_FIELDS.items():
            value = getattr(self, field)
            if value and not WasteCatalogEntry.is_valid(catalog, value):
                errors[field] = _("Not a valid e-RAEE code.")

        # e-RAEE needs to know who hands over the waste.
        if self.is_waste:
            for field in self.WASTE_FIELDS:
                if not getattr(self, field) and field not in errors:
                    errors[field] = _("Required when the devices are handed over as waste.")

        if errors:
            raise ValidationError(errors)


# Preparation for reuse: the operation of a PxR centre, and the only one from
# which a reused product can leave (e-RAEE 2000000017).
REUSE_OPERATIONS = ('R1401',)


class LotWasteMovement(models.Model):
    """What e-RAEE needs to know about a lot that comes in or leaves: who
    hands it over or receives it, how it travels and under which document.

    The devices, their codes and weights come from the lot itself (see
    ``eraee/report.py``).
    """

    class Direction(models.TextChoices):
        IN = 'in', _('Entry')
        OUT = 'out', _('Exit')

    class Destination(models.TextChoices):
        MANAGER = 'manager', _('Another waste manager')
        SHOP = 'shop', _('Shop or final user, prepared for reuse')
        FOREIGN = 'foreign', _('Abroad')

    lot = models.OneToOneField(Lot, on_delete=models.CASCADE, related_name='waste_movement')
    direction = models.CharField(
        _("Movement"), max_length=3, choices=Direction.choices, default=Direction.IN,
    )
    is_waste = models.BooleanField(
        _("Comes in as waste"), default=True,
        help_text=_("Devices donated as products, which were never waste, are not "
                    "declared to e-RAEE."),
    )
    date = models.DateField(_("Date"), null=True, blank=True)

    # Who hands it over (entries) or receives it (exits).
    depositor_type = models.CharField(_("Depositor type"), max_length=2, blank=True, default='')
    destination_type = models.CharField(
        _("Destination"), max_length=8, choices=Destination.choices, blank=True, default='',
    )
    counterparty_nif = models.CharField(_("Tax ID (NIF)"), max_length=20, blank=True, default='')
    counterparty_name = models.CharField(_("Legal name"), max_length=255, blank=True, default='')
    counterparty_nima = models.CharField(
        _("NIMA"), max_length=10, blank=True, default='', validators=[nima_validator],
    )
    counterparty_registration_number = models.CharField(
        _("Registration number"), max_length=50, blank=True, default='',
    )
    counterparty_registration_type = models.CharField(
        _("Registration type"), max_length=3, blank=True, default='',
    )
    counterparty_province_code = models.CharField(_("Province"), max_length=2, blank=True, default='')
    counterparty_municipality_code = models.CharField(
        _("Municipality"), max_length=6, blank=True, default='',
    )
    counterparty_address = models.CharField(_("Address"), max_length=255, blank=True, default='')

    operation = models.CharField(
        _("Operation at the facility"), max_length=5, blank=True, default='',
        help_text=_("Empty: the default operation of the organization."),
    )
    destination_operation = models.CharField(
        _("Operation at the destination"), max_length=5, blank=True, default='',
    )

    transporter_nif = models.CharField(_("Transporter tax ID (NIF)"), max_length=20, blank=True, default='')
    transporter_name = models.CharField(_("Transporter name"), max_length=255, blank=True, default='')
    transporter_nima = models.CharField(
        _("Transporter NIMA"), max_length=10, blank=True, default='', validators=[nima_validator],
    )
    transporter_registration_number = models.CharField(
        _("Transporter registration number"), max_length=50, blank=True, default='',
    )
    transporter_registration_type = models.CharField(
        _("Transporter registration type"), max_length=3, blank=True, default='',
    )

    di_identifier = models.CharField(
        _("Identification document (DI)"), max_length=100, blank=True, default='',
    )
    delivery_notes = models.CharField(
        _("Delivery notes"), max_length=255, blank=True, default='',
        help_text=_("References of the delivery notes, separated by commas, when "
                    "there is no DI."),
    )
    measured_weight_kg = models.DecimalField(
        _("Measured weight (kg)"), max_digits=10, decimal_places=3, null=True, blank=True,
        validators=[MinValueValidator(0)],
        help_text=_("Total weight on a scale ticket, if the lot was weighed."),
    )
    eraee_reference = models.CharField(
        _("e-RAEE reference"), max_length=100, blank=True, default='',
        help_text=_("Batch or container code of e-RAEE that comes with the material, if any."),
    )
    observations = models.TextField(_("Observations"), blank=True, default='')
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    CATALOG_FIELDS = {
        'depositor_type': WasteCatalogEntry.Catalog.DEPOSITOR_TYPE,
        'counterparty_registration_type': WasteCatalogEntry.Catalog.REGISTRATION_TYPE,
        'counterparty_province_code': WasteCatalogEntry.Catalog.PROVINCE,
        'counterparty_municipality_code': WasteCatalogEntry.Catalog.MUNICIPALITY,
        'operation': WasteCatalogEntry.Catalog.OPERATION,
        'destination_operation': WasteCatalogEntry.Catalog.OPERATION,
        'transporter_registration_type': WasteCatalogEntry.Catalog.REGISTRATION_TYPE,
    }

    def __str__(self):
        return f"{self.lot.name} - {self.direction}"

    @property
    def is_entry(self):
        return self.direction == self.Direction.IN

    def effective_operation(self, registration=None):
        """The operation at the facility, or the organization's default for
        entries."""
        if self.operation:
            return self.operation
        if self.is_entry and registration:
            return registration.default_entry_operation
        return ''

    def clean(self):
        errors = {}
        for field in ('counterparty_nif', 'transporter_nif'):
            setattr(self, field, getattr(self, field).strip().upper())
        for field, catalog in self.CATALOG_FIELDS.items():
            value = getattr(self, field)
            if value and not WasteCatalogEntry.is_valid(catalog, value):
                errors[field] = _("Not a valid e-RAEE code.")
        if self.counterparty_municipality_code and self.counterparty_province_code and \
                not self.counterparty_municipality_code.startswith(self.counterparty_province_code):
            errors['counterparty_municipality_code'] = _(
                "The municipality is not in the selected province.")
        if errors:
            raise ValidationError(errors)

    @classmethod
    def from_donor(cls, lot):
        """A new entry movement for ``lot``, filled in with what its donor
        answered, if anything."""
        movement = cls(lot=lot, direction=cls.Direction.IN)
        declaration = DonorWasteDeclaration.objects.filter(donor__lot=lot).first()
        if declaration:
            movement.is_waste = declaration.is_waste
            movement.counterparty_nif = declaration.nif
            movement.counterparty_name = declaration.name
            movement.depositor_type = declaration.depositor_type
            movement.counterparty_province_code = declaration.province_code
        offer = DonationOffer.objects.filter(lot=lot).first()
        if offer:
            movement.counterparty_address = offer.address
        return movement


@receiver(post_save, sender=Donor)
def donor_of_offer(sender, instance, created, **kwargs):
    """The answers of an accepted offer belong to the donor of its lot."""
    if created:
        DonorWasteDeclaration.objects.filter(
            offer__lot=instance.lot, donor__isnull=True,
        ).update(donor=instance)

from contextlib import contextmanager

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager
from django.core.validators import (
    MaxValueValidator,
    MinValueValidator,
    RegexValidator,
    URLValidator,
)
from django.db import models, transaction
from django.db.models import ProtectedError
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils.translation import gettext_lazy as _

from evidence.models import CredentialProperty
from utils.constants import ALGOS


ALGORITHMS = [(x, x) for x in ALGOS.keys()]

class QRContentType(models.TextChoices):
    NONE = 'NONE', _("No QR on label")
    DEVICE_ID = 'INTERNAL', _("Internal Product ID")
    DEVICE_INVENTORY = 'INVENTORY', _("Product inventory URL")
    PUBLIC_VIEW = 'PUBLIC', _("Public Product View")
    DPP_URL = 'DPP', _("DPP URL (DPP or Inventory)")
    DID = 'DID', _("DID (Fallback to Short ID)")

class LabelVersion(models.TextChoices):
    V1 = 'V1', _("Version 1 (Classic)")
    V2 = 'V2', _("Version 2 (Modern Customizable)")

class LabelOrientation(models.TextChoices):
    HORIZONTAL = 'HORIZONTAL', _("Horizontal (Landscape)")
    VERTICAL = 'VERTICAL', _("Vertical (Portrait)")

PROCESS_CHOICES = [
    ('9511', _('Repair of computers and peripheral equipment (9511)')),
    ('3830', _('Materials recovery and recycling (3830)')),
    ('3313', _('Repair of electronic and optical equipment (3313)')),
    ('4649', _('Wholesale of other household goods (4649)')),
    ('0000', _('Other / General Facility')),
]

def default_printed_properties():
    return ["ID"]

class Institution(models.Model):
    name = models.CharField(
        _("Name"),
        max_length=255,
        unique=True,
        help_text=_("Official registered name of the organization.")
    )
    logo = models.CharField(
        _("Logo URL"),
        max_length=255,
        blank=True,
        null=True,
        help_text=_("A public URL pointing to the organization's logo image.")
    )

    responsable_person = models.CharField(
        _("Responsible Person"),
        max_length=255,
        blank=True,
        null=True,
        help_text=_("The primary person responsible for the operations at this facility.")
    )
    supervisor_person = models.CharField(
        _("Supervisor"),
        max_length=255,
        blank=True,
        null=True,
        help_text=_("The person supervising this facility or organization.")
    )

    facility_id_uri = models.URLField(
        _("Facility ID"),
        max_length=500,
        blank=True,
        null=True,
        validators=[URLValidator(schemes=['http', 'https', 'did'])],
        help_text=_("Global URI (or URL) for this facility (e.g., https://www.myweb.com).")
    )
    facility_description = models.TextField(
        _("Facility Description"),
        blank=True,
        null=True,
        help_text=_("A detailed description of the facility's main activities and scope.")
    )
    country = models.CharField(
        _("Country of Operation"),
        max_length=2,
        blank=True,
        null=True,
        validators=[RegexValidator(r'^[A-Z]{2}$', _("Must be a 2-letter uppercase ISO code (e.g. AU, DE)"))],
        help_text=_("ISO 3166-1 alpha-2 code (e.g., AU, US, DE).")
    )

    street_address = models.CharField(
        _("Street Address"),
        max_length=255,
        blank=True,
        null=True,
        help_text=_("The physical street address of the facility.")
    )
    postal_code = models.CharField(
        _("Postal Code"),
        max_length=20,
        blank=True,
        null=True,
        help_text=_("The postal or ZIP code.")
    )
    location = models.CharField(
        _("City/Locality"),
        max_length=100,
        blank=True,
        null=True,
        help_text=_("The city, town, or locality name.")
    )
    region = models.CharField(
        _("State/Region"),
        max_length=100,
        blank=True,
        null=True,
        help_text=_("The state, province, or geographic region.")
    )

    algorithm = models.CharField(
        _("Algorithm"),
        max_length=30,
        default='ereuse24',
        choices=ALGORITHMS,
        help_text=_("The default algorithm used for product aggregation."),
    )

    registered_id = models.CharField(
        _("Registered ID"),
        max_length=100,
        blank=True,
        null=True,
        help_text=_("Business Registration Number (e.g., CUIT, VAT).")
    )
    process_category_code = models.CharField(
        _("Primary Facility Activity"),
        max_length=10,
        choices=PROCESS_CHOICES,
        default='0000',
        help_text=_("UN ISIC classification for the primary operations.")
    )

    @property
    def latest_facility_credential(self):
        return self.credentialproperty_set.filter(
            key=CredentialProperty.CredentialType.DFR
        ).order_by('-created').first()

    def __str__(self):
        return self.name


class FacilityClaim(models.Model):
    TOPIC_CHOICES = [
        ("environment.waste", _("Environment - Waste")),
        ("environment.energy", _("Environment - Energy")),
        ("environment.emissions", _("Environment - Emissions")),
        ("circularity.content", _("Circularity - Content")),
        ("circularity.design", _("Circularity - Design")),
        ("social.labour", _("Social - Labour")),
        ("governance.compliance", _("Governance - Compliance")),
    ]

    institution = models.ForeignKey(
        Institution,
        on_delete=models.CASCADE,
        related_name="claims"
    )
    description = models.CharField(
        _("Claim Description"),
        max_length=255,
        help_text=_("E.g., Certified ISO 14001 Environmental Management System or Registered WEEE Processing Facility.")
    )
    topic_code = models.CharField(
        _("Conformity Topic"),
        max_length=50,
        choices=TOPIC_CHOICES
    )
    admin_name = models.CharField(
        _("Administering Body"),
        max_length=255,
        help_text=_("E.g., Environmental Protection Agency, Ministry of Environment, or ISO.")
    )
    admin_url = models.URLField(
        _("Administering Body URL"),
        blank=True,
        null=True,
        help_text=_("E.g., https://www.epa.gov/ or https://www.iso.org/")
    )
    assessment_date = models.DateField(
        _("Assessment Date"),
        blank=True,
        null=True,
        help_text=_("The date the audit or certification was granted.")
    )
    evidence_url = models.URLField(
        _("Evidence URL"),
        max_length=1024,
        blank=True,
        null=True,
        help_text=_("Link to the certificate PDF or a Digital Conformity Credential (DCC).")
    )
    evidence_name = models.CharField(
        _("Evidence Document Name"),
        max_length=255,
        blank=True,
        null=True,
        help_text=_("E.g., 'ISO 14001 Certificate 2024.pdf'")
    )

    def __str__(self):
        return f"{self.topic_code} - {self.admin_name}"

class InstitutionLabelSettings(models.Model):
    institution = models.OneToOneField(
        Institution,
        on_delete=models.CASCADE,
        verbose_name=_("Institution"),
        help_text=_("The institution these settings belong to."),
        related_name='settings'
    )

    # --- QR Settings ---
    qr_content_type = models.CharField(
        _("QR Code Content"),
        max_length=20,
        choices=QRContentType.choices,
        default=QRContentType.DEVICE_ID,
        help_text=_("Determines what data is embedded inside the QR code.")
    )
    qr_printed_properties = models.JSONField(
        _("Properties to Print"),
        default=default_printed_properties,
        blank=True,
        help_text=_("List of product properties (e.g., 'ram', 'cpu', 'storage') to print alongside the QR code.")
    )
    qr_include_logo = models.BooleanField(
        _("Print Institution Logo"),
        default=True,
        help_text=_("Check to include the institution's logo (if exists) on printed QR labels.")
    )
    qr_label_header = models.CharField(
        _("Label Header Text"),
        max_length=100,
        default="Property of ...",
        blank=True,
        help_text=_("Text printed at the top of the label.")
    )
    qr_label_version = models.CharField(
        _("Label Version"),
        max_length=2,
        choices=LabelVersion.choices,
        default=LabelVersion.V1,
        help_text=_("Select the visual template for the labels.")
    )
    qr_label_orientation = models.CharField(
        _("Label Orientation"),
        max_length=15,
        choices=LabelOrientation.choices,
        default=LabelOrientation.HORIZONTAL,
        help_text=_("Only applies to Version 2.")
    )
    qr_label_columns = models.PositiveIntegerField(
        _("Labels per row"),
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(10)],
        help_text=_("Set to 0 for adaptive.")
    )
    qr_width_mm = models.PositiveIntegerField(
        _("Label Width (mm)"),
        default=50,
        validators=[MinValueValidator(0), MaxValueValidator(200)],
        help_text=_("Set to 0 for adaptive.")
    )
    qr_height_mm = models.PositiveIntegerField(
        _("Label Height (mm)"),
        default=30,
        validators=[MinValueValidator(0), MaxValueValidator(200)],
        help_text=_("Set to 0 for adaptive.")
    )
    qr_font_size = models.PositiveIntegerField(
        _("Font Size (pt)"),
        default=4,
        validators=[MinValueValidator(4), MaxValueValidator(24)],
        help_text=_("Base text size for properties. Header is scaled slightly larger.")
    )


class InstitutionDPPSettings(models.Model):

    DPP_SUPPORTED_VERSIONS = [
        ('untp-0.7.0', _('UNTP Standard v0.7.0')),
        # Future version could look like: ('untp-1.0.0', _('UNTP Standard v1.0.0')),
    ]

    institution = models.OneToOneField(
        Institution,
        on_delete=models.CASCADE,
        verbose_name=_("Institution"),
        related_name='integration_settings'
    )

    dpp_enabled = models.BooleanField(
        default=False,
        verbose_name=_("Enable DPP Features")
    )

    api_base_url = models.URLField(
        _("Signing Service Base URL"),
        max_length=1024,
        blank=True,
        null=True,
        help_text=_("The root URL of the IdHub instance (e.g., https://idhub.example.com/api/v1/)")
    )

    signing_auth_token = models.CharField(
        _("Signing API Token"),
        max_length=1024,
        blank=True,
        null=True,
        help_text=_("Bearer token for the signing service.")
    )

    issuer_did = models.CharField(
        _("Issuer DID"),
        max_length=255,
        blank=True, null=True,
        validators=[RegexValidator(r'^did:[a-z0-9]+:.+', _("Invalid DID format"))],
        help_text=_("The DID used by this client on the signing service.")
    )

    active_dpp_standard = models.CharField(
        _("Active Protocol Standard"),
        max_length=50,
        choices=DPP_SUPPORTED_VERSIONS,
        default='untp-0.7.0',
        help_text=_("The DPP standard version your backend will use to format the credentials.")
    )

    dpp_schema = models.CharField(
        max_length=255,
        default="DigitalProductPassport.json",
        help_text="Active schema for Product Passports"
    )

    dte_schema = models.CharField(
        max_length=255,
        default="DigitalTraceabilityEvent.json",
        help_text="Active schema for Traceability Events (Make/Move/Modify)"
    )

    dfr_schema = models.CharField(
        max_length=255,
        default="DigitalFacilityRecord.json",
        help_text="Active schema for Facility Records"
    )

    def __str__(self):
        return f"Config: {self.institution.name} ({self.api_base_url})"


class UserManager(BaseUserManager):
    def create_user(self, email, institution, password=None, commit=True):
        """
        Creates and saves a User with the given email, date of
        birth and password.
        """
        if not email:
            raise ValueError("Users must have an email address")

        user = self.model(
            email=self.normalize_email(email),
            institution=institution
        )

        user.set_password(password)
        if commit:
            user.save(using=self._db)
        return user

    def create_superuser(self, email, institution, password=None):
        """
        Creates and saves a superuser with the given email and password.
        """
        user = self.create_user(
            email,
            institution,
            password=password,
            commit=False
        )

        user.is_admin = True
        user.save(using=self._db)
        return user

    def create_circuit_manager(self, email, institution, password=None):
        """
        Creates and saves a circuit manager with the given email and password.
        """
        user = self.create_user(
            email,
            institution=institution,
            password=password,
        )
        user.is_circuit_manager = True
        user.save(using=self._db)
        return user

    def create_shop(self, email, institution, password=None):
        """
        Creates and saves a shop with the given email and password.
        """
        user = self.create_user(
            email,
            institution=institution,
            password=password,
        )
        user.is_shop = True
        user.save(using=self._db)
        return user


class User(AbstractBaseUser):
    email = models.EmailField(
        _('Email address'),
        max_length=255,
        unique=True,
    )
    is_active = models.BooleanField(_("is active"), default=True)
    is_admin = models.BooleanField(_("is admin"), default=False)
    is_circuit_manager = models.BooleanField(_("is circuitmanager"), default=False)
    is_shop = models.BooleanField(_("is shop"), default=False)
    first_name = models.CharField(_("First name"), max_length=255, blank=True, null=True)
    last_name = models.CharField(_("Last name"), max_length=255, blank=True, null=True)
    accept_gdpr = models.BooleanField(default=False)
    institution = models.ForeignKey(Institution, on_delete=models.CASCADE, related_name="users")

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ['institution']

    def delete(self, **kwargs):
        if self.pk == 1:
            raise ProtectedError(
                f"User #{self.pk} is a protected user and cannot be deleted",
                self
            )
        super().delete(**kwargs)

    def save(self, *args, **kwargs):
        if self.pk == 1:
            self.is_admin = True
            self.is_active = True
        super().save(*args, **kwargs)

    def __str__(self):
        return self.email

    def has_perm(self, perm, obj=None):
        "Does the user have a specific permission?"
        # Simplest possible answer: Yes, always
        return True

    def has_module_perms(self, app_label):
        "Does the user have permissions to view the app `app_label`?"
        # Simplest possible answer: Yes, always
        return True

    def get_full_name(self):
        if self.first_name:
            return f"{self.first_name}{self.last_name}"


    @property
    def is_staff(self):
        "Is the user a member of staff?"
        # Simplest possible answer: All admins are staff
        return self.is_admin

    @property
    def username(self):
        "Is the email of the user"
        return self.email


class UserProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='profile'
    )

    language = models.CharField(
        _("Language"),
        max_length=10,
        choices=settings.LANGUAGES,
        default=settings.LANGUAGE_CODE,
        help_text=_("The user's preferred language for the interface.")
    )

    pinned_lots = models.ManyToManyField(
        "lot.Lot",
        blank=True,
        help_text=_("Lots the user wants to see on their dashboard.")
    )

    pinned_states = models.ManyToManyField(
        "action.StateDefinition",
        blank=True,
        help_text=_("States the user wants to see on their dashboard.")
    )

    def __str__(self):
        return f"Profile for {self.user.email}"


class InstitutionCache(models.Model):
    """Per-institution cache of values that are expensive to compute on
    every render, such as the sidebar counters.

    One row per institution. Pages only read it; it is kept up to date from
    Python at the points that change each value, and every value can be
    recomputed from its source to repair drift.

    ``inbox_count``: ProductCache rows of the institution whose root is in
    no lot of that institution. Same definition as Device.count_unassigned()
    and as the rows listed by the Inbox.
    """

    institution = models.OneToOneField(
        Institution,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="cache",
    )
    inbox_count = models.IntegerField(default=0)

    def __str__(self):
        return f"Cache for {self.institution.name}"

    @classmethod
    def lock(cls, institution):
        """Lock the institution's cache row until the transaction ends.

        Call it inside transaction.atomic() *before* checking whether a
        write changes a counter (e.g. "is this root in another lot?"), so
        concurrent writers of the same institution queue up and never see
        the same pre-state. Institutions do not wait for each other.
        Creates the row if it is missing. No-op lock on SQLite.
        """
        return cls.objects.select_for_update().get_or_create(
            institution=institution
        )[0]

    @classmethod
    def get_inbox(cls, institution):
        """Current inbox_count, always read from the table.

        A missing row (e.g. an institution loaded from a fixture) is created
        with a recount instead of breaking every page that shows the badge.
        """
        count = (
            cls.objects.filter(institution=institution)
            .values_list("inbox_count", flat=True)
            .first()
        )
        return cls.recount_inbox(institution) if count is None else count

    @staticmethod
    def _counted_in_inbox(institution, root):
        """True if ``root`` has a ProductCache row of the institution and
        is in no lot of that institution: the inbox_count definition
        applied to one root. Lots of other institutions do not count.
        """
        # Lazy imports: lot.models and device.models import this module.
        from device.product_cache import ProductCache
        from lot.models import DeviceLot

        if not ProductCache.objects.filter(
            owner=institution, root=root
        ).exists():
            return False
        return not DeviceLot.objects.filter(
            lot__owner=institution, device_id=root
        ).exists()

    @classmethod
    @contextmanager
    def track_inbox(cls, institution, root):
        """Wrap a write that may move ``root`` in or out of the Inbox.

        Locks the cache row, notes whether the root counts before the
        write, runs it, and bumps by the difference afterwards. Works the
        same for creates, updates and deletes of any number of rows, since
        the delta is taken per root, never per row. If the write raises,
        the transaction rolls back and nothing is bumped.
        """
        with transaction.atomic():
            cls.lock(institution)
            before = cls._counted_in_inbox(institution, root)
            yield
            after = cls._counted_in_inbox(institution, root)
            cls.bump_inbox(institution, int(after) - int(before))

    @classmethod
    def bump_inbox(cls, institution, delta):
        """Add ``delta`` to inbox_count with a single UPDATE.

        Never read, add and save(): that loses concurrent increments.
        The caller is expected to hold lock() when the delta depends on a
        check it made. A missing row is left alone; recount repairs it.
        """
        if delta:
            cls.objects.filter(institution=institution).update(
                inbox_count=models.F("inbox_count") + delta
            )

    @classmethod
    def recount_inbox(cls, institution):
        """Recompute inbox_count from its source and store it.

        Under lock(), so no bump of this institution interleaves with the
        count. Returns the new value.
        """
        from device.models import Device

        with transaction.atomic():
            row = cls.lock(institution)
            row.inbox_count = Device.count_unassigned(institution)
            row.save(update_fields=["inbox_count"])
        return row.inbox_count

    @classmethod
    def reconcile_inbox(cls, institution, v0, total):
        """Store ``total`` only if inbox_count still holds ``v0``.

        For callers that count without locking (the Inbox view): read v0
        *before* counting, then call this. If a bump landed in between the
        UPDATE matches no row and the next reconciliation fixes it.
        Returns True if it wrote.
        """
        if total == v0:
            return False
        return bool(
            cls.objects.filter(
                institution=institution, inbox_count=v0
            ).update(inbox_count=total)
        )


@receiver(post_save, sender=Institution)
def create_institution_cache(sender, instance, created, raw=False, **kwargs):
    """Every institution has its cache row from the start.

    Institutions created before the migration got theirs from its seed.
    Skipped for fixtures (raw), which load their own rows if any.
    """
    if created and not raw:
        InstitutionCache.objects.get_or_create(institution=instance)

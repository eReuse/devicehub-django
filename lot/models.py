import uuid

from django.db import models, transaction
from django.db.models import Max
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from utils.constants import (
    STR_SIZE,
    STR_EXTEND_SIZE,
)

from user.models import User, Institution
from evidence.models import Property, RootAlias
# from device.models import Device


class LotTag(models.Model):
    name = models.CharField(max_length=STR_SIZE, blank=False, null=False)
    owner = models.ForeignKey(Institution, on_delete=models.CASCADE)
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    inbox = models.BooleanField(default=False)
    order = models.PositiveIntegerField(default=0)

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.pk:
            # set the order to be last
            max_order = LotTag.objects.filter(owner=self.owner).aggregate(Max('order'))['order__max']
            self.order = (max_order or 0) + 1
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        institution = self.owner
        order = self.order
        super().delete(*args, **kwargs)
        # Adjust the order of other instances
        LotTag.objects.filter(owner=institution, order__gt=order).update(order=models.F('order') - 1)


class DeviceLot(models.Model):
    lot = models.ForeignKey("Lot", on_delete=models.CASCADE)
    device_id = models.CharField(max_length=STR_EXTEND_SIZE, blank=False, null=False)


class Lot(models.Model):
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)
    name = models.CharField(max_length=STR_SIZE, blank=True, null=True)
    code = models.CharField(max_length=STR_SIZE, blank=True, null=True)
    description = models.CharField(max_length=STR_SIZE, blank=True, null=True)
    archived = models.BooleanField(default=False)
    owner = models.ForeignKey(Institution, on_delete=models.CASCADE)
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    type = models.ForeignKey(LotTag, on_delete=models.CASCADE)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['owner', 'name', 'type'], name='unique_institution_and_name')
        ]

    def add(self, v):
        aliases = RootAlias.physical_aliases(self.owner, v)
        if DeviceLot.objects.filter(lot=self, device_id__in=aliases).exists():
            return
        DeviceLot.objects.create(
            lot=self, device_id=RootAlias.resolve_root(self.owner, v)
        )

    def remove(self, v):
        aliases = RootAlias.physical_aliases(self.owner, v)
        DeviceLot.objects.filter(lot=self, device_id__in=aliases).delete()

    @property
    def devices(self):
        return DeviceLot.objects.filter(lot=self)

    def device_count(self):
        return self.devices.count()


class LotProperty(Property):
    lot  = models.ForeignKey(Lot, on_delete=models.CASCADE)

    class Type(models.IntegerChoices):
        SYSTEM = 0, "System"
        USER = 1, "User"

    type = models.SmallIntegerField(choices=Type.choices, default=Type.USER)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["key", "lot"], name="property_unique_type_key_lot")
            ]


class LotSubscription(models.Model):
    class Type(models.IntegerChoices):
        CIRCUIT_MANAGER = 0, _("Circuit Manager")
        SHOP = 1, _("Shop")

    lot = models.ForeignKey(Lot, on_delete=models.CASCADE)
    user = models.ForeignKey(User, on_delete=models.CASCADE, null=False, blank=False)
    type = models.SmallIntegerField(choices=Type.choices)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["lot", "user"], name="unique_lot_user")
        ]

    @property
    def is_circuit_manager(self):
        return self.type == self.Type.CIRCUIT_MANAGER

    @property
    def is_shop(self):
        return self.type == self.Type.SHOP


class Donor(models.Model):
    """The donor of an incoming lot. On its web page it checks the devices
    that the organization registered when they arrived, and accepts them
    (reconciliation) or reports differences with what it offered, to be
    clarified outside DeviceHub, by email or phone."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reconciliation = models.DateTimeField(_("Reconciliation"), null=True, blank=True)
    lot = models.ForeignKey(Lot, on_delete=models.CASCADE)
    email = models.EmailField(
        _('Email address'),
        max_length=255,
    )
    comment = models.TextField(_("Comment"), blank=True)
    # Kept once the donor accepts, as a record that there were differences.
    differences = models.DateTimeField(_("Differences reported"), null=True, blank=True)


class DonationOffer(models.Model):
    """Devices that a donor offers to the organization, before they arrive.

    An admin invites the donor by email and the donor describes the offer
    on a web page with no login: like the donor web, the link is the
    credential. If the organization accepts it, it becomes an incoming lot
    with this donor.
    """

    class Status(models.TextChoices):
        INVITED = 'invited', _('Invited')
        SUBMITTED = 'submitted', _('Pending')
        ACCEPTED = 'accepted', _('Accepted')
        REJECTED = 'rejected', _('Rejected')

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)
    owner = models.ForeignKey(Institution, on_delete=models.CASCADE)
    # Who invited the donor, and is told when the donor sends the offer.
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    email = models.EmailField(_('Email address'), max_length=255)
    status = models.CharField(
        _("Status"), max_length=10, choices=Status.choices, default=Status.INVITED,
    )
    submitted = models.DateTimeField(_("Sent by the donor"), null=True, blank=True)
    lot = models.OneToOneField(
        Lot, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='donation_offer',
    )

    # What the donor fills in.
    name = models.CharField(_("Organization"), max_length=STR_SIZE, blank=True, default='')
    contact_name = models.CharField(_("Contact person"), max_length=STR_SIZE, blank=True, default='')
    phone = models.CharField(_("Phone"), max_length=STR_SIZE, blank=True, default='')
    description = models.TextField(
        _("Which devices do you offer?"), blank=True, default='',
        help_text=_("For example: 20 laptops and 5 desktops, about 5 years old, with chargers."),
    )
    units = models.PositiveIntegerField(_("Approximate number of devices"), null=True, blank=True)
    address = models.TextField(_("Pickup address"), blank=True, default='')
    available_from = models.DateField(_("Available from"), null=True, blank=True)
    notes = models.TextField(_("Notes"), blank=True, default='')

    class Meta:
        ordering = ['-created']

    def __str__(self):
        return self.name or self.email

    @property
    def is_open(self):
        """The donor can still fill it in or change it."""
        return self.status in (self.Status.INVITED, self.Status.SUBMITTED)

    def submit(self):
        if not self.submitted:
            self.submitted = timezone.now()
        self.status = self.Status.SUBMITTED
        self.save()

    def accept(self, name, type, user):
        """The incoming lot of this offer, with the donor already added."""
        with transaction.atomic():
            self.lot = Lot.objects.create(name=name, type=type, owner=self.owner, user=user)
            self.status = self.Status.ACCEPTED
            self.save()
            Donor.objects.create(lot=self.lot, email=self.email)
        return self.lot

    def reject(self):
        self.status = self.Status.REJECTED
        self.save()


class Beneficiary(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sign_conditions = models.DateTimeField(_("Conditions"), null=True, blank=True)
    lot = models.ForeignKey(Lot, on_delete=models.CASCADE)
    shop = models.ForeignKey(LotSubscription, on_delete=models.CASCADE)
    email = models.EmailField(
        _('Email address'),
        max_length=255,
    )

    def add(self, v):
        aliases = RootAlias.physical_aliases(self.lot.owner, v)
        exist = DeviceBeneficiary.objects.filter(
            beneficiary__lot=self.lot, device_id__in=aliases
        ).exclude(status=DeviceBeneficiary.Status.RETURNED).exists()

        if exist:
            return

        DeviceBeneficiary.objects.create(
            beneficiary=self,
            device_id=RootAlias.resolve_root(self.lot.owner, v),
            status=DeviceBeneficiary.Status.INTERESTED
        )

    def remove(self, v):
        aliases = RootAlias.physical_aliases(self.lot.owner, v)
        DeviceBeneficiary.objects.filter(
            beneficiary=self, device_id__in=aliases
        ).delete()


class DeviceBeneficiary(models.Model):
    class Status(models.IntegerChoices):
        AVAILABLE = 0, _("Available")
        INTERESTED = 1, _("Interested")
        CONFIRMED = 2, _("Confirmed")
        DELIVERED = 3, _("Delivered")
        RETURNED = 4, _("Returned")

    beneficiary = models.ForeignKey("Beneficiary", on_delete=models.CASCADE)
    device_id = models.CharField(max_length=STR_EXTEND_SIZE, blank=False, null=False)
    status = models.SmallIntegerField(choices=Status.choices, default=Status.AVAILABLE)
    returned_place = models.CharField(max_length=500, blank=True, null=True)

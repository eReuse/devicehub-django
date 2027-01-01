import uuid

from django.db import models
from django.db.models import Max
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

    def has(self, v):
        aliases = RootAlias.physical_aliases(self.owner, v)
        return DeviceLot.objects.filter(lot=self, device_id__in=aliases).exists()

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
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reconciliation = models.DateTimeField(_("Reconciliation"), null=True, blank=True)
    lot = models.ForeignKey(Lot, on_delete=models.CASCADE)
    email = models.EmailField(
        _('Email address'),
        max_length=255,
    )


class BeneficiaryQuerySet(models.QuerySet):
    def managed_by(self, user):
        """Admins manage all those of their institution; a shop, only its own."""
        beneficiaries = self.filter(lot__owner=user.institution)
        if user.is_admin:
            return beneficiaries
        return beneficiaries.filter(shop__user=user)


class Beneficiary(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sign_conditions = models.DateTimeField(_("Conditions"), null=True, blank=True)
    lot = models.ForeignKey(Lot, on_delete=models.CASCADE)
    # Empty if an admin added it, or if the shop is no longer in the lot.
    shop = models.ForeignKey(
        LotSubscription, on_delete=models.SET_NULL, null=True, blank=True
    )
    email = models.EmailField(
        _('Email address'),
        max_length=255,
    )

    objects = BeneficiaryQuerySet.as_manager()

    def get_subscriptors(self):
        """Who is told about it: the circuit managers of the lot and its shop."""
        return LotSubscription.objects.filter(lot=self.lot).filter(
            models.Q(type=LotSubscription.Type.CIRCUIT_MANAGER)
            | models.Q(pk=self.shop_id)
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


class DeviceBeneficiaryQuerySet(models.QuerySet):
    def current_first(self):
        """The current assignment of a device before the returned ones."""
        returned = models.Q(status=DeviceBeneficiary.Status.RETURNED)
        return self.order_by(
            models.Case(models.When(returned, then=1), default=0), "-status", "-pk"
        )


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

    objects = DeviceBeneficiaryQuerySet.as_manager()

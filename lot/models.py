import uuid

from django.db import models, transaction
from django.db.models import Max
from django.utils.translation import gettext_lazy as _
from dashboard import counters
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

    class Meta:
        indexes = [
            # The Inbox counter triggers look up "is this root in any lot"
            # on every write; without it each check scans the whole table.
            models.Index(fields=["device_id"], name="lot_devicelot_device_idx"),
        ]


# Topic of the Inbox counter on the sidebar counters channel (see
# dashboard/counters.py). Hardcoded in the SQL of
# lot/migrations/0014_inbox_counter.py too: a migration must not import it,
# so keep both in step.
INBOX_TOPIC = "inbox"


class InboxCounter(models.Model):
    """How many canonical devices of an institution sit in no lot.

    Same definition as Device.count_unassigned(): ProductCache rows of the
    institution whose root has no DeviceLot row in any of its lots. On
    Postgres the value is kept by triggers on ProductCache and DeviceLot
    (see migration 0014), which add or subtract one as roots enter or leave
    the Inbox and notify INBOX_TOPIC; it is never recounted on a write.
    The triggers have no SQLite equivalent, so there the value is computed
    on every read instead.
    """

    institution = models.OneToOneField(
        Institution, on_delete=models.CASCADE, primary_key=True)
    unassigned = models.IntegerField(default=0)

    @classmethod
    def get_value(cls, institution):
        """Current Inbox size of ``institution``, for display."""
        if not counters.is_supported():
            return cls._count(institution)
        value = (
            cls.objects.filter(institution=institution)
            .values_list("unassigned", flat=True)
            .first()
        )
        if value is None:
            # The institution trigger creates the row, so this only happens
            # if it was removed by hand; recount() puts it back.
            value = cls.recount(institution)[1]
        return value

    @classmethod
    def recount(cls, institution):
        """Recompute the exact value and store it.

        The safety net for the incremental counter (reconcile_inbox_counter
        command). Holds the institution's counters lock, the one the
        triggers take, so no trigger can apply a delta between the count and
        the write. Notifies listeners only when the stored value was wrong.
        Returns ``(stored, value)``: what the row held under the lock (None
        if there was no row) and the exact value now stored.
        """
        supported = counters.is_supported()
        with transaction.atomic():
            if supported:
                counters.lock_institution(institution.pk)
            # get_or_create survives a concurrent creation of the same row.
            counter, created = cls.objects.get_or_create(institution=institution)
            stored = None if created else counter.unassigned
            value = cls._count(institution)
            if stored != value:
                counter.unassigned = value
                counter.save(update_fields=["unassigned"])
                if supported:
                    counters.notify(INBOX_TOPIC, institution.pk)
        return stored, value

    @classmethod
    def badges(cls, institution_id):
        """Reader of INBOX_TOPIC for the live sidebar (dashboard.counters)."""
        institution = Institution.objects.filter(pk=institution_id).first()
        if institution is None:
            return {}
        return {"inbox": cls.get_value(institution)}

    @staticmethod
    def _count(institution):
        # Lazy import: device.models imports this module.
        from device.models import Device
        return Device.count_unassigned(institution)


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
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reconciliation = models.DateTimeField(_("Reconciliation"), null=True, blank=True)
    lot = models.ForeignKey(Lot, on_delete=models.CASCADE)
    email = models.EmailField(
        _('Email address'),
        max_length=255,
    )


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

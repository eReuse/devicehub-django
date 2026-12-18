import uuid
from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from device.models import Device
from evidence.models import SystemProperty
from user.models import Institution


class FakeEvidence:
    """Stand-in for evidence.models.Evidence: no xapian, only the photo flag
    and the parsed components (a dict for web forms, as in the real one)."""

    photos = set()
    components = {}

    def __init__(self, uuid):
        self.uuid = uuid

    def is_photo_evidence(self):
        return self.uuid in self.photos

    def get_components(self):
        return self.components.get(self.uuid, [])

    def is_web_snapshot(self):
        return isinstance(self.get_components(), dict)


class LastEvidenceTests(TestCase):
    """get_last_evidence() returns the newest evidence that is not a photo,
    like merged_export_fields() and the product list do."""

    ALIAS = "ereuse24:abc123"

    def setUp(self):
        self.institution = Institution.objects.create(name="Test")
        self.now = timezone.now()
        FakeEvidence.photos = set()
        FakeEvidence.components = {}

    def _evidence(self, days_ago, photo=False, components=None):
        sp = SystemProperty.objects.create(
            owner=self.institution, uuid=uuid.uuid4(), value=self.ALIAS,
        )
        SystemProperty.objects.filter(pk=sp.pk).update(
            created=self.now - timedelta(days=days_ago),
        )
        if photo:
            FakeEvidence.photos.add(sp.uuid)
        if components is not None:
            FakeEvidence.components[sp.uuid] = components
        return sp.uuid

    def _last_uuid(self):
        # Patched only here: saving a SystemProperty also builds Devices
        # through signals, and those need the real Evidence.
        with patch("device.models.Evidence", FakeEvidence):
            device = Device(id=self.ALIAS, owner=self.institution)
            return device.get_last_evidence().uuid

    def test_returns_newest_evidence(self):
        self._evidence(days_ago=10)
        newest = self._evidence(days_ago=1)
        self._evidence(days_ago=5)
        self.assertEqual(self._last_uuid(), newest)

    def test_skips_newer_photo_evidence(self):
        self._evidence(days_ago=10)
        snapshot = self._evidence(days_ago=5)
        self._evidence(days_ago=1, photo=True)
        self.assertEqual(self._last_uuid(), snapshot)

    def test_only_photos_falls_back_to_newest(self):
        self._evidence(days_ago=10, photo=True)
        newest = self._evidence(days_ago=1, photo=True)
        self.assertEqual(self._last_uuid(), newest)

    def test_storage_readings_of_a_web_form_scanned_later(self):
        # The usual order at a workshop: register with the form, then scan.
        self._evidence(days_ago=10, components={"ram_total": "8 GB"})
        self._evidence(days_ago=1, components=[
            {"type": "Storage", "serialNumber": "S1", "time of used": "10h"},
        ])
        with patch("device.models.Evidence", FakeEvidence):
            disks = Device(id=self.ALIAS, owner=self.institution).storage_readings()
        self.assertEqual(list(disks), ["S1"])
        self.assertEqual(len(disks["S1"]["readings"]), 1)

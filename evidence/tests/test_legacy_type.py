from django.test import SimpleTestCase

from evidence.models import Evidence


class LegacyTypeTests(SimpleTestCase):
    """The type of a legacy evidence is its chassis or type, not its model."""

    def type_of(self, **device):
        evidence = Evidence.__new__(Evidence)
        evidence.inxi = None
        evidence.doc = {"software": "Workbench", "device": {"model": "ProBook", **device}}
        return evidence.get_chassis()

    def test_type(self):
        self.assertEqual(self.type_of(type="Laptop", chassis="Netbook"), "Laptop")
        self.assertEqual(self.type_of(type="Desktop", chassis="Tower"), "Desktop")
        self.assertEqual(self.type_of(type="Desktop"), "Desktop")
        self.assertEqual(self.type_of(type="Server", chassis="Rack"), "Server")
        self.assertEqual(self.type_of(chassis="Rack"), "Rack")

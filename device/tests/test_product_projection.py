from django.test import SimpleTestCase

from device.models import Device
from device.product_projection import (
    BaseProjection,
    ComputerProjection,
    DefaultProjection,
    MobileProjection,
    ProjectionFactory,
)


class FakeEvidence:
    """Just the Evidence accessors the projection reads."""

    def __init__(self, chassis="", manufacturer="", model="", version="",
                 serial="", components=None, web=False, broken=False,
                 web_type=""):
        self.values = {
            "chassis": chassis, "manufacturer": manufacturer, "model": model,
            "version": version, "serial": serial,
        }
        self.components = components
        self.web = web
        self.doc = {"device": {"type": web_type}}
        self.broken = broken

    def _get(self, key):
        if self.broken:
            raise ValueError("unparseable evidence")
        return self.values[key]

    def get_chassis(self):
        return self._get("chassis")

    def get_manufacturer(self):
        return self._get("manufacturer")

    def get_model(self):
        return self._get("model")

    def get_version(self):
        return self._get("version")

    def get_serial_number(self):
        return self._get("serial")

    def get_components(self):
        return self.components

    def is_web_snapshot(self):
        return self.web


class ProductProjectionTests(SimpleTestCase):
    """Evidences arrive newest first; the projection is newest-wins."""

    def test_newest_value_wins_and_gaps_come_from_older_evidences(self):
        newer = FakeEvidence(chassis="Laptop", model="T480s")
        older = FakeEvidence(chassis="Laptop", manufacturer="Lenovo", model="T480")

        result = ComputerProjection("Laptop", [newer, older]).build()

        self.assertEqual(result.details["model"], "T480s")
        self.assertEqual(result.details["manufacturer"], "Lenovo")

    def test_components_come_from_one_inventory_only(self):
        newer = FakeEvidence(components=[{"type": "RamModule", "size": 8}])
        older = FakeEvidence(components=[{"type": "RamModule", "size": 4},
                                         {"type": "HardDrive"}])

        result = ComputerProjection("Laptop", [newer, older]).build()

        self.assertEqual(result.components, [{"type": "RamModule", "size": 8}])

    def test_web_form_attributes_are_kept(self):
        web = FakeEvidence(components={"color": "black"}, web=True)

        result = DefaultProjection("Monitor", [web]).build()

        self.assertEqual(result.attributes, {"color": "black"})
        self.assertEqual(result.components, [])

    def test_unparseable_evidence_is_skipped(self):
        result = MobileProjection("Smartphone", [
            FakeEvidence(broken=True),
            FakeEvidence(chassis="Smartphone", manufacturer="Samsung"),
        ]).build()

        self.assertEqual(result.details["manufacturer"], "Samsung")

    def test_detect_type_prefers_a_known_type(self):
        evidences = [FakeEvidence(chassis="Photo"), FakeEvidence(chassis="Smartphone")]

        self.assertEqual(ProjectionFactory.detect_type(evidences), "Smartphone")

    def test_detect_type_falls_back_to_the_newest_unknown_type(self):
        evidences = [FakeEvidence(chassis=""), FakeEvidence(chassis="Container"),
                     FakeEvidence(chassis="Monitor")]

        self.assertEqual(ProjectionFactory.detect_type(evidences), "Container")

    def test_detect_type_reads_the_type_chosen_in_the_web_form(self):
        web = FakeEvidence(chassis="Websnapshot", web=True, web_type="Smartphone")

        self.assertEqual(ProjectionFactory.detect_type([web]), "Smartphone")
        self.assertEqual(
            BaseProjection.detail_values(web)["type"], "Smartphone"
        )

    def test_phones_and_tablets_use_the_mobile_projection(self):
        for product_type in (Device.Types.SMARTPHONE, Device.Types.TABLET):
            self.assertIs(ProjectionFactory.PROJECTIONS[product_type], MobileProjection)

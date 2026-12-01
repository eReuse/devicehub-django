import json
from types import SimpleNamespace

from django.test import SimpleTestCase, TestCase

from credentials.identifiers import is_unit_identifier, serial_hint
from credentials.untp_0_7_0 import UNTP070DPPBuilder

SERIAL = "ZZTEST123456"  # fictitious


def device(websnapshot=False, components=None):
    export = {"type": "Laptop", "manufacturer": "HP", "model": "HP ProBook 450 G2", "cpu_model": "Intel Core i5-5200U",
              "ram_total": "8 GiB", "drive": "SSD 256 GB", "serial": SERIAL}
    return SimpleNamespace(id="custom_id:abc123", shortid="ABC123", did=None, is_websnapshot=websnapshot,
                           components=components if components is not None else {}, components_export=lambda: export)


INSTITUTION = SimpleNamespace(id=1, name="Refurbisher", country="ES", facility_id_uri="did:web:refurbisher.example.org")


class NoUnitIdentifiers(TestCase):
    def test_only_the_last_characters_of_the_serial_number(self):
        subject = UNTP070DPPBuilder().build(device(), INSTITUTION)
        self.assertNotIn("itemNumber", subject)
        self.assertNotIn("serial", subject["characteristics"])
        self.assertNotIn(SERIAL, json.dumps(subject, ensure_ascii=False))
        self.assertNotIn(SERIAL[:-4], json.dumps(subject, ensure_ascii=False))
        self.assertEqual(subject["characteristics"]["itemNumberHint"], "••••3456")
        self.assertEqual(subject["characteristics"]["model"], "HP ProBook 450 G2")

    def test_web_snapshot_keeps_its_fields_but_not_identifiers(self):
        kv = {"manufacturer": "Fairphone", "model": "FP5", "storage": "256 GB", "Serial Number": SERIAL,
              "IMEI 1": "000000000000001", "wifi_mac": "00:00:00:00:00:01"}
        subject = UNTP070DPPBuilder().build(device(websnapshot=True, components=kv), INSTITUTION)
        self.assertEqual(subject["characteristics"], {"manufacturer": "Fairphone", "model": "FP5", "storage": "256 GB",
                                                      "itemNumberHint": "••••3456"})
        self.assertNotIn("itemNumber", subject)
        self.assertEqual(len(kv), 6)  # the device's own data is not modified


class PreviousPassport(TestCase):
    def test_link_back_to_the_superseded_passport(self):
        previous = {"url": "https://dh.example.org/evidence/credential/1/", "date": "2026-05-03"}
        subject = UNTP070DPPBuilder().build(device(), INSTITUTION, post_data={"repair_guide": "https://example.org/repair"},
                                            previous_passport=previous)
        links = {d["linkURL"]: d for d in subject["relatedDocument"]}
        self.assertIn("https://example.org/repair", links)  # the repair guide is kept
        self.assertEqual(links[previous["url"]]["linkName"], "Previous passport (2026-05-03)")
        self.assertEqual(links[previous["url"]]["linkType"], "https://test.uncefact.org/vocabulary/linkTypes/dpp")

    def test_first_passport_has_no_link(self):
        subject = UNTP070DPPBuilder().build(device(), INSTITUTION, previous_passport=None)
        self.assertNotIn("Previous passport", json.dumps(subject))


class Facility(TestCase):
    def test_institution_without_facility_id_gets_one(self):
        inst = SimpleNamespace(id=7, name="Refurbisher", country="ES", facility_id_uri=None)
        subject = UNTP070DPPBuilder().build(device(), inst)
        self.assertEqual(subject["producedAtFacility"]["id"], "urn:uuid:7")  # never null: it could not be signed


class UnitIdentifierKeys(SimpleTestCase):
    def test_keys(self):
        for k in ("serial", "Serial Number", "serial_number", "SN", "IMEI", "IMEI 2", "imei2", "MAC", "wifi_mac",
                  "MAC address", "uuid", "ICCID"):
            self.assertTrue(is_unit_identifier(k), k)
        for k in ("model", "manufacturer", "storage", "machine", "imaging", "snapshot", "ram_total", "cpu_cores"):
            self.assertFalse(is_unit_identifier(k), k)


class SerialHint(SimpleTestCase):
    def test_rules(self):
        self.assertEqual(serial_hint("5CD1234567XY"), "••••67XY")
        self.assertEqual(serial_hint("ABC1234"), "••••4")  # 7 characters: 6 stay hidden
        self.assertIsNone(serial_hint("ABC123"))  # too short to hide enough
        self.assertEqual(serial_hint("5CD 1234 567XY"), "••••67XY")
        self.assertEqual(len(serial_hint("A" * 40)), len("••••") + 4)  # the mask does not tell the length
        self.assertIsNone(serial_hint("00:1A:2B:3C:4D:5E"))  # MAC address
        self.assertIsNone(serial_hint("490154203237518"))  # IMEI (valid check digit)
        for empty in (None, "", "NA", "To be filled by O.E.M.", "Default string"):
            self.assertIsNone(serial_hint(empty))

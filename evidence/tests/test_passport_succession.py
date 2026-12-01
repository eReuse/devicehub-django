"""A new passport of a unit supersedes the previous one: it links back to it, and the old page says so."""
import uuid
from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone

from credentials.services import CredentialService, unit_passports
from evidence.models import CredentialProperty, SystemProperty
from user.models import Institution


def passport(owner, sysprop, days_ago):
    cp = CredentialProperty.objects.create(owner=owner, sysprop=sysprop, key=CredentialProperty.CredentialType.DPP,
                                           value=f"urn:uuid:{uuid.uuid4()}",
                                           credential={
                                               "@context": ["https://www.w3.org/ns/credentials/v2"],
                                               "type": ["DigitalProductPassport", "VerifiableCredential"],
                                               "id": f"urn:uuid:{uuid.uuid4()}",
                                               "issuer": {"type": ["CredentialIssuer"], "id": "did:web:x", "name": "Refurbisher"},
                                               "validFrom": "2026-11-30T00:00:00Z",
                                               "credentialSubject": {"type": ["Product"], "id": "did:web:x:1", "name": "Unit 1"},
                                               "proof": {"type": "Ed25519Signature2018", "proofPurpose": "assertionMethod",
                                                         "verificationMethod": "did:web:x#key", "created": "2026-11-30T00:00:00Z",
                                                         "jws": "x"}})
    CredentialProperty.objects.filter(pk=cp.pk).update(created=timezone.now() - timedelta(days=days_ago))
    cp.refresh_from_db()
    return cp


@override_settings(LANGUAGE_CODE="en")
class PassportSuccession(TestCase):
    def setUp(self):
        self.inst = Institution.objects.create(name="Refurbisher")
        self.other = Institution.objects.create(name="Other")
        # one unit, two evidences (each passport hangs from the latest one when issued)
        self.sp1 = SystemProperty.objects.create(owner=self.inst, uuid=uuid.uuid4(), value="ereuse24:unit1")
        self.sp2 = SystemProperty.objects.create(owner=self.inst, uuid=uuid.uuid4(), value="ereuse24:unit1")
        self.first = passport(self.inst, self.sp1, days_ago=30)
        self.second = passport(self.inst, self.sp2, days_ago=1)
        self.unit = SimpleNamespace(get_properties=lambda: SystemProperty.objects.filter(owner=self.inst,
                                                                                         value="ereuse24:unit1"))

    def test_unit_passports_newest_first_and_only_the_issuers(self):
        sp_other = SystemProperty.objects.create(owner=self.other, uuid=uuid.uuid4(), value="ereuse24:unit1")
        passport(self.other, sp_other, days_ago=0)
        self.assertEqual(list(unit_passports(self.inst, self.unit.get_properties())), [self.second, self.first])

    def test_a_new_passport_links_to_the_latest_one(self):
        request = RequestFactory().get("/")
        previous = CredentialService(institution=self.inst).get_previous_passport(self.unit, request)
        self.assertEqual(previous["url"], f"http://testserver/evidence/credential/{self.second.uuid}/")
        self.assertEqual(previous["date"], self.second.created.date().isoformat())

    def test_the_superseded_page_points_to_the_newer_one(self):
        with mock.patch("evidence.views.Device", return_value=self.unit):
            old = self.client.get(f"/evidence/credential/{self.first.uuid}/").content.decode()
            new = self.client.get(f"/evidence/credential/{self.second.uuid}/").content.decode()
        self.assertIn("supersedes this one", old)
        self.assertIn(f'href="/evidence/credential/{self.second.uuid}/"', old)
        self.assertNotIn("supersedes this one", new)

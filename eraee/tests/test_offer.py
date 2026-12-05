# Tests for the e-RAEE questions of a donation offer, and the demo data of
# the whole story, from the offer to the exit.

from io import StringIO

from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from device.models import DeviceType
from device.tests.test_device_type import make_admin, make_institution
from eraee import report
from eraee.models import DonorWasteDeclaration, LotWasteMovement
from eraee.tests.test_donor import WASTE_ANSWERS, enable_eraee
from lot.models import DonationOffer, Donor, Lot, LotTag
from lot.tests.test_offer import OFFER


@override_settings(ERAEE_ENABLED=True)
class OfferAnswerTest(TestCase):

    def setUp(self):
        self.institution = make_institution()
        enable_eraee(self.institution)
        make_admin(self.institution)
        self.tag = LotTag.objects.create(name="Entrada", owner=self.institution)
        self.offer = DonationOffer.objects.create(owner=self.institution, email='donor@test.com')
        self.client = Client()
        self.web = reverse('lot:web_offer', args=[self.offer.id])
        self.url = reverse('eraee:offer_answer', args=[self.offer.id])

    def test_questions_before_sending(self):
        r = self.client.post(self.web, OFFER)
        self.assertRedirects(r, self.url, fetch_redirect_response=False)
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.status, DonationOffer.Status.INVITED)

        # What the donor already said.
        r = self.client.get(self.url)
        self.assertEqual(r.context['form'].initial['name'], 'Empresa donante SL')
        self.assertEqual(r.context['form'].initial['estimated_units'], 20)

        r = self.client.post(self.url, WASTE_ANSWERS)
        self.assertRedirects(r, self.web, fetch_redirect_response=False)
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.status, DonationOffer.Status.SUBMITTED)
        declaration = self.offer.waste_declaration
        self.assertIsNotNone(declaration.answered_at)
        self.assertIsNone(declaration.donor)

    def test_answers_pass_to_the_lot(self):
        self.client.post(self.web, OFFER)
        self.client.post(self.url, WASTE_ANSWERS)
        self.client.login(email="admin@test.com", password="pass1234")
        r = self.client.get(reverse('lot:offer', args=[self.offer.id]))
        self.assertContains(r, "Donor answers")

        self.client.post(reverse('lot:offer', args=[self.offer.id]), {'name': 'Donación', 'type': self.tag.id})
        lot = Lot.objects.get(name='Donación')
        declaration = DonorWasteDeclaration.objects.get()
        self.assertEqual(declaration.donor.lot, lot)

        movement = LotWasteMovement.from_donor(lot)
        self.assertEqual(movement.counterparty_nif, 'B00000000')
        self.assertEqual(movement.counterparty_address, 'Carrer 1, Barcelona')

        # Deleting the offer keeps the donor's answers.
        self.offer.delete()
        self.assertTrue(DonorWasteDeclaration.objects.filter(donor__lot=lot).exists())

    def test_closed_offer(self):
        self.offer.reject()
        self.assertRedirects(self.client.get(self.url), self.web, fetch_redirect_response=False)
        self.client.post(self.url, WASTE_ANSWERS)
        self.assertFalse(DonorWasteDeclaration.objects.exists())

    def test_organization_without_eraee(self):
        self.institution.waste_registration.delete()
        self.assertEqual(self.client.get(self.url).status_code, 404)
        # The offer is sent with no questions.
        self.client.post(self.web, OFFER)
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.status, DonationOffer.Status.SUBMITTED)


@override_settings(ERAEE_ENABLED=True)
class DemoDataTest(TestCase):

    def setUp(self):
        self.institution = make_institution("example-org")
        make_admin(self.institution)
        for name in ("Entrada", "Salida"):
            LotTag.objects.create(name=name, owner=self.institution)
        # As the demo of the instance creates it.
        Lot.objects.create(name="donante-orgB", owner=self.institution,
                           type=LotTag.objects.get(name="Entrada"))
        for name in ("Laptop", "Desktop"):
            DeviceType.objects.create(institution=self.institution, name=name)

    def test_from_the_offer_to_the_exit(self):
        call_command('load_eraee_demo_data', stdout=StringIO())
        statuses = set(DonationOffer.objects.values_list('status', flat=True))
        self.assertEqual(statuses, set(DonationOffer.Status.values))

        for name, units in (("Donación Empresa Ejemplo", 13), ("Venta Botiga Exemple", 6)):
            lot = Lot.objects.get(name=name)
            lines = report.device_lines(lot, lot.waste_movement)
            issues = report.validate(lot, lot.waste_movement, lines)
            self.assertEqual(len(lines), units)
            self.assertEqual([i.message for i in issues if i.is_error], [], name)

        # A donor accepted with a comment, and another reports differences.
        self.assertTrue(Donor.objects.filter(reconciliation__isnull=False).exclude(comment='').exists())
        self.assertTrue(Donor.objects.filter(reconciliation__isnull=True, differences__isnull=False).exists())

        # Run twice, as a demo that restarts may do.
        call_command('load_eraee_demo_data', stdout=StringIO())
        self.assertEqual(DonationOffer.objects.count(), 4)

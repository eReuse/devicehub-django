# Tests for the donor's answer on its web page: it accepts the devices
# received, with an optional comment, or reports differences with what it
# offered, which are clarified outside DeviceHub.

from django.core import mail
from django.test import Client, TestCase
from django.urls import reverse

from device.tests.test_device_type import make_admin, make_institution, make_user
from lot.models import DonationOffer, Donor, Lot, LotSubscription, LotTag


class DonorAnswerTest(TestCase):

    def setUp(self):
        self.institution = make_institution()
        self.admin = make_admin(self.institution)
        self.manager = make_user(self.institution)
        tag = LotTag.objects.create(name="Entrada", owner=self.institution)
        self.lot = Lot.objects.create(name="Donación", owner=self.institution, type=tag)
        LotSubscription.objects.create(
            lot=self.lot, user=self.manager, type=LotSubscription.Type.CIRCUIT_MANAGER)
        self.donor = Donor.objects.create(lot=self.lot, email="donor@test.com")
        self.client = Client()
        self.web = reverse('lot:web_donor', args=[self.lot.pk, self.donor.id])

    def test_accept_with_a_comment(self):
        r = self.client.post(self.web, {'accept': '', 'comment': 'Falta un cargador'})
        self.assertRedirects(r, self.web, fetch_redirect_response=False)
        self.donor.refresh_from_db()
        self.assertIsNotNone(self.donor.reconciliation)
        self.assertEqual(self.donor.comment, 'Falta un cargador')
        self.assertIsNone(self.donor.differences)

        self.assertEqual([m.to for m in mail.outbox], [['user@test.com']])
        self.assertIn('Donación', mail.outbox[0].body)
        self.assertIn('Falta un cargador', mail.outbox[0].body)

        r = self.client.get(self.web)
        self.assertContains(r, 'Falta un cargador')
        self.assertNotContains(r, 'name="accept"')
        # Once accepted, nothing changes from the donor web.
        self.assertEqual(self.client.post(self.web, {'differences': '', 'comment': 'x'}).status_code, 404)

    def test_differences_need_a_comment(self):
        r = self.client.post(self.web, {'differences': '', 'comment': '  '})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Explain the differences in the comment.")
        self.donor.refresh_from_db()
        self.assertIsNone(self.donor.differences)
        self.assertEqual(len(mail.outbox), 0)

    def test_differences_then_accept(self):
        comment = 'Ofrecimos 20 portátiles y en la lista hay 18'
        r = self.client.post(self.web, {'differences': '', 'comment': comment})
        self.assertRedirects(r, self.web, fetch_redirect_response=False)
        self.donor.refresh_from_db()
        self.assertIsNotNone(self.donor.differences)
        self.assertIsNone(self.donor.reconciliation)
        self.assertEqual(mail.outbox[0].to, ['user@test.com'])
        self.assertIn(comment, mail.outbox[0].body)
        self.assertIn(reverse('lot:del_donor', args=[self.lot.pk]), mail.outbox[0].body)

        # The donor sees it is pending, and can still accept.
        r = self.client.get(self.web)
        self.assertContains(r, "you reported differences")
        self.assertContains(r, 'name="accept"')

        # The organization sees it in the Donor tab.
        self.client.login(email="admin@test.com", password="pass1234")
        r = self.client.get(reverse('lot:del_donor', args=[self.lot.pk]))
        self.assertContains(r, "the donor reported differences")
        self.assertContains(r, comment)
        self.client.logout()

        # Clarified by email, the donor accepts: the record of the
        # differences stays.
        self.client.post(self.web, {'accept': '', 'comment': comment + '. Aclarado.'})
        self.donor.refresh_from_db()
        self.assertIsNotNone(self.donor.reconciliation)
        self.assertIsNotNone(self.donor.differences)

    def test_whoever_invited_the_donor_is_told(self):
        DonationOffer.objects.create(
            owner=self.institution, user=self.admin, email='donor@test.com', lot=self.lot,
            status=DonationOffer.Status.ACCEPTED)
        self.client.post(self.web, {'differences': '', 'comment': 'Faltan dos'})
        self.assertEqual(sorted(m.to[0] for m in mail.outbox), ['admin@test.com', 'user@test.com'])

    def test_opening_the_old_accept_link_does_not_accept(self):
        r = self.client.get(reverse('lot:accept_donor', args=[self.lot.pk, self.donor.id]))
        self.assertRedirects(r, self.web, fetch_redirect_response=False)
        self.donor.refresh_from_db()
        self.assertIsNone(self.donor.reconciliation)

    def test_wrong_lot(self):
        web = reverse('lot:web_donor', args=[self.lot.pk + 1, self.donor.id])
        self.assertEqual(self.client.post(web, {'accept': ''}).status_code, 404)

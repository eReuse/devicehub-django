# Tests for donation offers: an admin invites a donor by email, the donor
# describes the offer on a page with no login and the organization accepts
# it as an incoming lot, or rejects it.

from django.core import mail
from django.test import Client, TestCase
from django.urls import reverse

from device.tests.test_device_type import make_admin, make_institution, make_user
from lot.models import DonationOffer, Donor, Lot, LotTag

OFFER = {
    'name': 'Empresa donante SL',
    'contact_name': 'Marta',
    'description': '20 portátiles',
    'units': '20',
    'address': 'Carrer 1, Barcelona',
    'available_from': '2026-12-20',
}


class OfferTestCase(TestCase):

    def setUp(self):
        self.institution = make_institution()
        self.admin = make_admin(self.institution)
        make_user(self.institution)
        self.tag = LotTag.objects.create(name="Entrada", owner=self.institution)
        self.client = Client()
        self.client.login(email="admin@test.com", password="pass1234")

    def invite(self, email="donor@test.com"):
        self.client.post(reverse('lot:offers'), {'email': email})
        return DonationOffer.objects.get(email=email)


class InviteTest(OfferTestCase):

    def test_invite(self):
        r = self.client.post(reverse('lot:offers'), {'email': 'donor@test.com'})
        offer = DonationOffer.objects.get()
        self.assertRedirects(r, reverse('lot:offer', args=[offer.id]), fetch_redirect_response=False)
        self.assertEqual((offer.owner, offer.user, offer.status),
                         (self.institution, self.admin, DonationOffer.Status.INVITED))

        web = reverse('lot:web_offer', args=[offer.id])
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['donor@test.com'])
        self.assertIn(web, mail.outbox[0].body)
        # Also to copy and send by hand, where the site sends no email.
        r = self.client.get(reverse('lot:offer', args=[offer.id]))
        self.assertContains(r, web)

        r = self.client.get(reverse('lot:offers'))
        self.assertContains(r, 'donor@test.com')

    def test_only_admins(self):
        self.client.login(email="user@test.com", password="pass1234")
        self.assertEqual(self.client.get(reverse('lot:offers')).status_code, 403)
        self.assertEqual(self.client.post(reverse('lot:offers'), {'email': 'x@test.com'}).status_code, 403)
        self.assertFalse(DonationOffer.objects.exists())

    def test_anonymous(self):
        self.client.logout()
        self.assertEqual(self.client.post(reverse('lot:offers'), {'email': 'x@test.com'}).status_code, 302)
        self.assertFalse(DonationOffer.objects.exists())

    def test_offer_of_another_organization(self):
        other = make_institution("Other")
        offer = DonationOffer.objects.create(owner=other, email='donor@test.com')
        self.assertEqual(self.client.get(reverse('lot:offer', args=[offer.id])).status_code, 404)


class DonorPageTest(OfferTestCase):

    def setUp(self):
        super().setUp()
        self.offer = self.invite()
        mail.outbox = []
        self.client.logout()
        self.web = reverse('lot:web_offer', args=[self.offer.id])

    def test_send_the_offer(self):
        r = self.client.get(self.web)
        self.assertContains(r, self.institution.name)

        r = self.client.post(self.web, OFFER)
        self.assertRedirects(r, self.web, fetch_redirect_response=False)
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.status, DonationOffer.Status.SUBMITTED)
        self.assertEqual((self.offer.name, self.offer.units), ('Empresa donante SL', 20))
        # Who invited the donor is told, once.
        self.assertEqual(mail.outbox[0].to, ['admin@test.com'])
        self.assertIn(reverse('lot:offer', args=[self.offer.id]), mail.outbox[0].body)

        self.client.post(self.web, dict(OFFER, units='25'))
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.units, 25)
        self.assertEqual(len(mail.outbox), 1)

    def test_required_fields(self):
        r = self.client.post(self.web, dict(OFFER, description=''))
        self.assertEqual(r.status_code, 200)
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.status, DonationOffer.Status.INVITED)

    def test_closed_offer(self):
        self.offer.reject()
        r = self.client.get(self.web)
        self.assertContains(r, "cannot accept this offer")
        self.assertEqual(self.client.post(self.web, OFFER).status_code, 404)


class DecideTest(OfferTestCase):

    def setUp(self):
        super().setUp()
        self.offer = self.invite()
        self.client.post(reverse('lot:web_offer', args=[self.offer.id]), OFFER)
        self.url = reverse('lot:offer', args=[self.offer.id])

    def test_accept(self):
        r = self.client.post(self.url, {'name': 'Donación Empresa', 'type': self.tag.id})
        lot = Lot.objects.get(name='Donación Empresa')
        self.assertRedirects(r, reverse('dashboard:lot', args=[lot.id]), fetch_redirect_response=False)
        self.offer.refresh_from_db()
        self.assertEqual((self.offer.status, self.offer.lot), (DonationOffer.Status.ACCEPTED, lot))
        self.assertEqual((lot.owner, lot.type), (self.institution, self.tag))
        self.assertEqual(Donor.objects.get(lot=lot).email, 'donor@test.com')

        # The donor page of the lot has what is needed to arrange the
        # pickup, and links to the offer.
        r = self.client.get(reverse('lot:del_donor', args=[lot.id]))
        self.assertContains(r, 'mailto:donor@test.com')
        self.assertContains(r, 'Carrer 1, Barcelona')
        self.assertContains(r, self.url)
        # It can no longer change.
        self.assertEqual(self.client.post(self.url, {'name': 'Otra', 'type': self.tag.id}).status_code, 404)
        self.assertEqual(self.client.post(reverse('lot:del_offer', args=[self.offer.id])).status_code, 404)

    def test_lot_name_already_used(self):
        Lot.objects.create(name='Donación Empresa', owner=self.institution, type=self.tag)
        r = self.client.post(self.url, {'name': 'Donación Empresa', 'type': self.tag.id})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Donor.objects.exists())

    def test_reject_and_delete(self):
        r = self.client.post(reverse('lot:reject_offer', args=[self.offer.id]))
        self.assertRedirects(r, reverse('lot:offers'), fetch_redirect_response=False)
        self.offer.refresh_from_db()
        self.assertEqual(self.offer.status, DonationOffer.Status.REJECTED)

        self.client.post(reverse('lot:del_offer', args=[self.offer.id]))
        self.assertFalse(DonationOffer.objects.exists())

    def test_only_admins(self):
        self.client.login(email="user@test.com", password="pass1234")
        self.assertEqual(self.client.post(self.url, {'name': 'X', 'type': self.tag.id}).status_code, 403)
        self.assertEqual(self.client.post(reverse('lot:reject_offer', args=[self.offer.id])).status_code, 403)
        self.assertEqual(self.client.post(reverse('lot:del_offer', args=[self.offer.id])).status_code, 403)
        self.assertFalse(Lot.objects.filter(name='X').exists())
        self.assertTrue(DonationOffer.objects.exists())


class DonorTabTest(OfferTestCase):
    """The admins of the organization see the donor of a lot: they often
    have to pick the devices up and agree on it with the donor."""

    def setUp(self):
        super().setUp()
        self.lot = Lot.objects.create(name='Donación', owner=self.institution, type=self.tag)
        Donor.objects.create(lot=self.lot, email='donor@test.com')
        self.donor_page = reverse('lot:del_donor', args=[self.lot.id])

    def test_admin(self):
        r = self.client.get(reverse('lot:properties', args=[self.lot.id]))
        self.assertContains(r, self.donor_page)
        r = self.client.get(self.donor_page)
        self.assertContains(r, 'mailto:donor@test.com')
        self.assertEqual(r.context['title'], 'Lot Donación - Donor')

    def test_user(self):
        self.client.login(email="user@test.com", password="pass1234")
        r = self.client.get(reverse('lot:properties', args=[self.lot.id]))
        self.assertNotContains(r, self.donor_page)
        self.assertEqual(self.client.get(self.donor_page).status_code, 404)

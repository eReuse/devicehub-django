# Tests for the donor's answer on its web page: it accepts the devices
# received, with an optional comment, or reports differences with what it
# offered or handed over, which are clarified outside DeviceHub.

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from device.tests.test_device_type import make_admin, make_institution, make_user
from lot.models import Donor, Lot, LotSubscription, LotTag


@override_settings(ENABLE_EMAIL=True)
class DonorAnswerTest(TestCase):

    def setUp(self):
        self.institution = make_institution()
        self.admin = make_admin(self.institution)
        self.manager = make_user(self.institution)
        self.shop = make_user(self.institution, email="shop@test.com")
        tag = LotTag.objects.create(name="Entrada", owner=self.institution)
        self.lot = Lot.objects.create(name="Donació L'Hospitalet", owner=self.institution, type=tag)
        LotSubscription.objects.create(
            lot=self.lot, user=self.manager, type=LotSubscription.Type.CIRCUIT_MANAGER)
        LotSubscription.objects.create(
            lot=self.lot, user=self.shop, type=LotSubscription.Type.SHOP)
        self.donor = Donor.objects.create(lot=self.lot, email="donor@test.com")
        self.web = reverse('lot:web_donor', args=[self.lot.pk, self.donor.id])
        self.tab = reverse('lot:del_donor', args=[self.lot.pk])

    def recipients(self):
        return sorted(m.to[0] for m in mail.outbox)

    def test_accept_without_comment(self):
        r = self.client.post(self.web, {'accept': '', 'comment': ''})
        self.assertRedirects(r, self.web)
        self.donor.refresh_from_db()
        self.assertIsNotNone(self.donor.reconciliation)
        self.assertIsNone(self.donor.differences)
        self.assertNotIn("comment", mail.outbox[0].body)

    def test_accept_with_a_comment(self):
        self.client.post(self.web, {'accept': '', 'comment': "Els carregadors van a part"})
        self.donor.refresh_from_db()
        self.assertIsNotNone(self.donor.reconciliation)

        # Every subscriber is told, as before, now with the name of the lot.
        self.assertEqual(self.recipients(), ['shop@test.com', 'user@test.com'])
        self.assertIn("Donació L'Hospitalet", mail.outbox[0].subject)
        self.assertIn("Donació L'Hospitalet", mail.outbox[0].body)
        self.assertIn("Els carregadors van a part", mail.outbox[0].body)

        r = self.client.get(self.web)
        self.assertContains(r, "Els carregadors van a part")
        self.assertNotContains(r, 'name="accept"')

    def test_nothing_changes_once_accepted(self):
        self.client.post(self.web, {'accept': '', 'comment': 'Tot bé'})
        r = self.client.post(self.web, {'differences': '', 'comment': 'x'})
        self.assertEqual(r.status_code, 404)
        self.donor.refresh_from_db()
        self.assertEqual(self.donor.comment, 'Tot bé')
        self.assertIsNone(self.donor.differences)

    def test_differences_need_a_comment(self):
        r = self.client.post(self.web, {'differences': '', 'comment': '  '})
        self.assertContains(r, "Explain the differences in the comment.")
        self.donor.refresh_from_db()
        self.assertIsNone(self.donor.differences)
        self.assertEqual(mail.outbox, [])

    def test_differences_then_accept(self):
        comment = "En vam lliurar 20 i n'hi ha 18"
        r = self.client.post(self.web, {'differences': '', 'comment': comment})
        self.assertRedirects(r, self.web)
        self.donor.refresh_from_db()
        self.assertIsNotNone(self.donor.differences)
        self.assertIsNone(self.donor.reconciliation)

        # Only who can clarify them is told.
        self.assertEqual(self.recipients(), ['user@test.com'])
        self.assertIn("Donació L'Hospitalet", mail.outbox[0].subject)
        self.assertIn(comment, mail.outbox[0].body)
        self.assertIn(self.tab, mail.outbox[0].body)

        r = self.client.get(self.web)
        self.assertContains(r, "you reported differences")

        # Once clarified, the donor accepts and the record stays.
        self.client.post(self.web, {'accept': '', 'comment': comment})
        self.donor.refresh_from_db()
        self.assertIsNotNone(self.donor.reconciliation)
        self.assertIsNotNone(self.donor.differences)

    def test_admins_are_told_without_circuit_manager(self):
        LotSubscription.objects.filter(user=self.manager).delete()
        self.client.post(self.web, {'differences': '', 'comment': 'Falten dos'})
        self.assertEqual(self.recipients(), ['admin@test.com'])

    def test_the_organization_sees_the_answer(self):
        self.client.post(self.web, {'differences': '', 'comment': 'Falten dos'})
        for email in ("admin@test.com", "user@test.com"):
            self.client.login(email=email, password="pass1234")
            r = self.client.get(reverse('lot:participants', args=[self.lot.pk]))
            self.assertContains(r, self.tab)
            self.assertContains(r, "Differences to clarify")
            r = self.client.get(self.tab)
            self.assertContains(r, "the donor reported differences")
            self.assertTrue(r.context['title'].endswith("- Donor"))
            self.assertContains(r, "Falten dos")

    def test_the_shop_does_not_see_the_donor_tab(self):
        self.client.login(email="shop@test.com", password="pass1234")
        r = self.client.get(reverse('lot:participants', args=[self.lot.pk]))
        self.assertNotContains(r, self.tab)
        self.assertEqual(self.client.get(self.tab).status_code, 404)

    def test_opening_a_link_does_not_accept(self):
        self.client.get(self.web)
        r = self.client.get(reverse('lot:accept_donor', args=[self.lot.pk, self.donor.id]))
        self.assertRedirects(r, self.web)
        self.donor.refresh_from_db()
        self.assertIsNone(self.donor.reconciliation)

    def test_donor_of_another_lot(self):
        web = reverse('lot:web_donor', args=[self.lot.pk + 1, self.donor.id])
        self.assertEqual(self.client.post(web, {'accept': ''}).status_code, 404)

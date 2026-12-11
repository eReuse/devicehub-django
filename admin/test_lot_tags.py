from django.test import TestCase, Client
from django.urls import reverse

from device.tests.test_device_type import make_institution, make_admin
from lot.models import LotTag


class LotTagNameTest(TestCase):
    # The name of a lot group only has to be unique within its institution.

    def setUp(self):
        self.institution = make_institution()
        make_admin(self.institution)
        LotTag.objects.create(owner=make_institution("Other"), name="Donations")
        self.client = Client()
        self.client.login(email="admin@test.com", password="pass1234")

    def test_add_with_a_name_of_another_institution(self):
        self.client.post(reverse('admin:add_lot_tag'), {'name': 'Donations'})
        self.assertTrue(LotTag.objects.filter(
            owner=self.institution, name='Donations').exists())

    def test_rename_to_a_name_of_another_institution(self):
        tag = LotTag.objects.create(owner=self.institution, name='Entrada')
        self.client.post(reverse('admin:edit_lot_tag', args=[tag.pk]), {'name': 'Donations'})
        tag.refresh_from_db()
        self.assertEqual(tag.name, 'Donations')

    def test_rename_keeping_the_same_name(self):
        tag = LotTag.objects.create(owner=self.institution, name='Entrada')
        response = self.client.post(
            reverse('admin:edit_lot_tag', args=[tag.pk]), {'name': 'Entrada'}, follow=True)
        self.assertContains(response, "Lot Group updated successfully.")

    def test_name_already_in_the_institution_is_refused(self):
        LotTag.objects.create(owner=self.institution, name='Donations')
        response = self.client.post(
            reverse('admin:add_lot_tag'), {'name': 'Donations'}, follow=True)
        self.assertEqual(LotTag.objects.filter(
            owner=self.institution, name='Donations').count(), 1)
        self.assertContains(response, "The name &#x27;Donations&#x27; exist.")

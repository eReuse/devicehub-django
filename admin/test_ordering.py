from django.test import TestCase, Client
from django.urls import reverse

from device.models import DeviceType
from device.tests.test_device_type import make_institution, make_admin
from lot.models import LotTag


class OrderingTest(TestCase):

    def setUp(self):
        # Created first, so the ids of the institution below do not start at 1.
        other = make_institution("Other")
        self.other_tag = LotTag.objects.create(owner=other, name="Theirs")
        self.other_dt = DeviceType.objects.create(institution=other, name="Theirs")
        institution = make_institution()
        make_admin(institution)
        self.inbox = LotTag.objects.create(owner=institution, name="Inbox", inbox=True)
        self.tag_a = LotTag.objects.create(owner=institution, name="A")
        self.tag_b = LotTag.objects.create(owner=institution, name="B")
        self.dt = DeviceType.objects.create(institution=institution, name="Container")
        self.client = Client()
        self.client.login(email="admin@test.com", password="pass1234")

    def test_inbox_stays_first(self):
        self.client.post(reverse('admin:update_lot_tag_order'), {
            'ordering': f"{self.tag_b.pk},{self.inbox.pk},{self.tag_a.pk}"})
        for tag, order in [(self.inbox, 1), (self.tag_b, 2), (self.tag_a, 3)]:
            tag.refresh_from_db()
            self.assertEqual(tag.order, order, tag.name)

    def test_panel_keeps_the_inbox_in_place(self):
        response = self.client.get(reverse('admin:tag_panel'))
        self.assertContains(response, 'class="bg-light no-sort"', count=1)

    def test_invalid_orderings_are_refused(self):
        tags = f"{self.inbox.pk},{self.tag_a.pk},{self.tag_b.pk}"
        for name, ordering in [
            ('admin:update_lot_tag_order', f"{self.other_tag.pk},{tags}"),
            ('admin:update_lot_tag_order', "999"),
            ('admin:update_lot_tag_order', ""),
            ('admin:update_device_type_order', f"{self.other_dt.pk},{self.dt.pk}"),
            ('admin:update_device_type_order', "999"),
            ('admin:update_device_type_order', ""),
        ]:
            with self.subTest(name=name, ordering=ordering):
                response = self.client.post(reverse(name), {'ordering': ordering}, follow=True)
                self.assertContains(response, "Invalid order.")
        self.other_tag.refresh_from_db()
        self.other_dt.refresh_from_db()
        self.assertEqual((self.other_tag.order, self.other_dt.order), (1, 1))

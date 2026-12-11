from django.test import TestCase, Client
from django.urls import reverse

from admin.urls import urlpatterns
from device.tests.test_device_type import make_institution, make_admin, make_user


class AdminOnlyTest(TestCase):

    def setUp(self):
        make_user(make_institution(), email="plain@test.com")
        self.client = Client()
        self.client.login(email="plain@test.com", password="pass1234")

    def test_non_admin_is_refused_on_every_request(self):
        for pattern in urlpatterns:
            url = reverse(
                f"admin:{pattern.name}",
                kwargs={name: 1 for name in pattern.pattern.converters})
            with self.subTest(pattern.name):
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(self.client.post(url).status_code, 403)


class PostOnlyViewsTest(TestCase):
    # Targets of the forms of the admin panels: opening them is not a page.

    def setUp(self):
        make_admin(make_institution())
        self.client = Client()
        self.client.login(email="admin@test.com", password="pass1234")

    def test_get_is_not_allowed(self):
        for name, args in [
            ('admin:delete_user', [1]),
            ('admin:delete_state_definition', [1]),
            ('admin:edit_state_definition', [1]),
            ('admin:update_state_order', []),
            ('admin:delete_lot_tag', [1]),
            ('admin:edit_lot_tag', [1]),
            ('admin:update_lot_tag_order', []),
            ('admin:delete_device_type', [1]),
            ('admin:edit_device_type', [1]),
            ('admin:update_device_type_order', []),
            ('admin:delete_device_type_attribute', [1]),
            ('admin:edit_device_type_attribute', [1]),
            ('admin:update_device_type_attribute_order', [1]),
        ]:
            with self.subTest(name):
                self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 405)

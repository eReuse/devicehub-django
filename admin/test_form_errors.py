from django.test import TestCase, Client
from django.urls import reverse

from action.models import StateDefinition
from device.models import DeviceType, DeviceTypeAttribute
from device.tests.test_device_type import make_institution, make_admin


class InvalidFormTest(TestCase):
    # The panel forms redirect back to the panel: say why nothing changed.

    def setUp(self):
        institution = make_institution()
        make_admin(institution)
        self.state = StateDefinition.objects.create(institution=institution, state="Repaired")
        self.dt = DeviceType.objects.create(institution=institution, name="Container")
        self.attr = DeviceTypeAttribute.objects.create(device_type=self.dt, name="weight")
        self.client = Client()
        self.client.login(email="admin@test.com", password="pass1234")

    def test_blank_name_is_reported(self):
        for name, args, field in [
            ('admin:add_state_definition', [], 'state'),
            ('admin:edit_state_definition', [self.state.pk], 'state'),
            ('admin:add_device_type', [], 'name'),
            ('admin:edit_device_type', [self.dt.pk], 'name'),
            ('admin:add_device_type_attribute', [self.dt.pk], 'name'),
            ('admin:edit_device_type_attribute', [self.attr.pk], 'name'),
        ]:
            with self.subTest(name):
                response = self.client.post(reverse(name, args=args), {field: ' '}, follow=True)
                self.assertContains(response, "There was an error with your submission.")

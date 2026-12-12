import uuid

from django.test import TestCase

from api.models import Token
from action.models import DeviceLog, Note, State, StateDefinition
from device.forms import DeviceAttributeFormSet, save_device_data
from evidence.forms import UserAliasForm
from evidence.models import SystemProperty
from user.models import Institution, User


def web_product(user, custom_id):
    """Register a product through the web form path and label it with custom_id."""
    formset = DeviceAttributeFormSet(data={"form-TOTAL_FORMS": "0", "form-INITIAL_FORMS": "0"})
    formset.is_valid()
    doc, prop = save_device_data(main_data={"type": "Smartphone"}, attribute_formset=formset, user=user)
    alias = UserAliasForm(data={"root": custom_id}, user=user, uuid=prop.uuid, instance=prop)
    assert alias.is_valid(), alias.errors
    alias.save()
    return doc


class DeviceStateApiTests(TestCase):
    """Read and change a product's state by its label id (custom_id)."""

    def setUp(self):
        self.institution = Institution.objects.create(name="Test")
        self.user = User.objects.create_user("u@example.org", self.institution, "1234")
        self.token = Token.objects.create(tag="test", token=uuid.uuid4(), owner=self.user)
        self.received_def = StateDefinition.objects.create(
            institution=self.institution, state="RECEIVED", order=1
        )
        self.install_def = StateDefinition.objects.create(
            institution=self.institution, state="INSTALL", order=2
        )
        self.test_def = StateDefinition.objects.create(
            institution=self.institution, state="TEST", order=3
        )
        self.first_snapshot = web_product(self.user, "000123")

    def get_logs(self, device_id):
        return self.client.get(
            f"/api/v1/devices/{device_id}/logs/",
            HTTP_AUTHORIZATION=f"Bearer {self.token.token}",
        )

    def state_request(self, method="get", payload=None):
        return getattr(self.client, method)(
            "/api/v1/devices/custom_id:000123/state/",
            data=payload,
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {self.token.token}",
        )

    def test_existing_custom_id_returns_the_device(self):
        resp = self.get_logs("custom_id:000123")

        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()["device"]["ID"], "custom_id:000123")

    def test_unknown_custom_id_is_404(self):
        resp = self.get_logs("custom_id:000132")

        self.assertEqual(resp.status_code, 404)

    def test_malformed_token_is_unauthorized(self):
        resp = self.client.get(
            "/api/v1/devices/custom_id:000123/state/",
            HTTP_AUTHORIZATION="Bearer not-a-uuid",
        )

        self.assertEqual(resp.status_code, 401)

    def test_get_state_lists_available_states(self):
        resp = self.state_request()

        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()["current_state"], "RECEIVED")
        self.assertEqual(
            resp.json()["available_states"], ["RECEIVED", "INSTALL", "TEST"]
        )

    def test_post_state_creates_state_note_and_logs(self):
        logs_before = DeviceLog.objects.count()
        resp = self.state_request("post", {
            "state": "INSTALL",
            "expected_previous_state": "RECEIVED",
            "comment": "Ready for installation",
        })

        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertTrue(resp.json()["changed"])
        self.assertEqual(resp.json()["previous_state"], "RECEIVED")
        self.assertEqual(resp.json()["current_state"], "INSTALL")
        self.assertEqual(State.current(self.institution, "custom_id:000123").state, "INSTALL")
        self.assertEqual(Note.objects.get().description, "Ready for installation")
        self.assertEqual(DeviceLog.objects.count() - logs_before, 2)

    def test_post_state_is_idempotent(self):
        payload = {"state": "INSTALL", "expected_previous_state": "RECEIVED"}
        self.assertEqual(self.state_request("post", payload).status_code, 200)

        resp = self.state_request("post", payload)

        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertFalse(resp.json()["changed"])
        self.assertEqual(State.current(self.institution, "custom_id:000123").state, "INSTALL")

    def test_post_state_advances_from_expected_state(self):
        self.assertEqual(self.state_request("post", {
            "state": "INSTALL", "expected_previous_state": "RECEIVED",
        }).status_code, 200)

        resp = self.state_request("post", {
            "state": "TEST", "expected_previous_state": "INSTALL",
        })

        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()["previous_state"], "INSTALL")
        self.assertEqual(resp.json()["current_state"], "TEST")
        self.assertEqual(State.current(self.institution, "custom_id:000123").state, "TEST")

    def test_post_state_rejects_stale_previous_state(self):
        State.change(self.institution, "custom_id:000123", self.install_def, user=self.user)

        resp = self.state_request("post", {
            "state": "TEST",
            "expected_previous_state": "RECEIVED",
        })

        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertEqual(State.current(self.institution, "custom_id:000123").state, "INSTALL")

    def test_post_state_rejects_unknown_state(self):
        resp = self.state_request("post", {
            "state": "NONEXISTENT",
            "expected_previous_state": "RECEIVED",
        })

        self.assertEqual(resp.status_code, 422, resp.content)

    def test_logs_keep_state_from_older_evidence(self):
        State.change(self.institution, "custom_id:000123", self.install_def, user=self.user)
        first_prop = SystemProperty.objects.get(uuid=self.first_snapshot["uuid"])
        second_uuid = str(uuid.uuid4())
        SystemProperty.objects.create(
            uuid=second_uuid,
            key=first_prop.key,
            value=first_prop.value,
            owner=self.institution,
            user=self.user,
        )

        resp = self.get_logs("custom_id:000123")

        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()["device"]["current_state"], "INSTALL")

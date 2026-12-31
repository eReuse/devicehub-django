import re

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from lot.models import Lot, LotTag
from user.models import Institution, User


PASSWORD = "a-long-test-passphrase"


@override_settings(ENABLE_EMAIL=True)
class LotInvitationTests(TestCase):

    def setUp(self):
        self.institution = Institution.objects.create(name="Inst")
        self.admin = User.objects.create(
            email="admin@test.local", institution=self.institution, is_admin=True)
        tag = LotTag.objects.create(name="t", owner=self.institution)
        self.lot = Lot.objects.create(name="L", owner=self.institution, type=tag)

    def invite(self, email, role):
        """Subscribe the email to the lot and return the message it gets."""
        self.client.force_login(self.admin)
        self.client.post(
            reverse("lot:subscription", args=[self.lot.pk]),
            {"user": email, "type": role})
        self.client.logout()
        return mail.outbox.pop()

    def password_link(self, body):
        return re.search(r'http://testserver(/[^\s"<]+/reset/[^\s"<]+)', body)

    def create_password(self, body):
        """Follow the link of the message, choose a password and log in."""
        form = self.client.get(self.password_link(body).group(1), follow=True)
        self.client.post(form.request["PATH_INFO"], {
            "new_password1": PASSWORD, "new_password2": PASSWORD})

    def assertCanLogIn(self, email):
        self.assertTrue(self.client.login(username=email, password=PASSWORD))

    def test_invited_users_can_create_their_password_and_log_in(self):
        for role in ("shop", "circuit_manager"):
            with self.subTest(role=role):
                email = f"{role}@test.local"
                message = self.invite(email, role)
                self.assertEqual(message.to, [email])
                html = message.alternatives[0][0]
                self.assertEqual(
                    self.password_link(html).group(1),
                    self.password_link(message.body).group(1))
                self.create_password(message.body)
                self.assertCanLogIn(email)

    def test_user_with_password_gets_no_link(self):
        User.objects.create_user("known@test.local", self.institution, PASSWORD)
        message = self.invite("known@test.local", "shop")
        self.assertIsNone(self.password_link(message.body))
        self.assertIsNone(self.password_link(message.alternatives[0][0]))

    def test_invited_user_can_ask_for_another_link(self):
        self.invite("sjd@test.local", "shop")
        self.client.post(
            reverse("login:password_reset"), {"email": "sjd@test.local"})
        self.create_password(mail.outbox.pop().body)
        self.assertCanLogIn("sjd@test.local")

    def test_inactive_user_cannot_ask_for_a_link(self):
        User.objects.create(
            email="old@test.local", institution=self.institution, is_active=False)
        self.client.post(
            reverse("login:password_reset"), {"email": "old@test.local"})
        self.assertEqual(mail.outbox, [])

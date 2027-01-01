import uuid

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from evidence.models import SystemProperty
from lot.models import (
    Beneficiary, DeviceBeneficiary, Donor, Lot, LotSubscription, LotTag,
)
from user.models import Institution, User


DEVICE = "ereuse24:aaaaaa"
Status = DeviceBeneficiary.Status
Type = LotSubscription.Type


class BeneficiaryAccessTests(TestCase):
    """Two shops in the same lot, each one with its own beneficiary."""

    def setUp(self):
        self.institution = Institution.objects.create(name="Inst")
        self.tag = LotTag.objects.create(name="t", owner=self.institution)
        self.lot = self.create_lot("L")
        self.admin = self.create_user("admin@test.local", is_admin=True)
        self.manager = self.create_user("manager@test.local")
        self.shop_user = self.create_user("shop@test.local")
        self.colleague = self.create_user("colleague@test.local")
        self.subscribe(self.lot, self.manager, Type.CIRCUIT_MANAGER)
        self.mine = self.create_beneficiary(
            "mine@test.local", self.subscribe(self.lot, self.shop_user))
        self.theirs = self.create_beneficiary(
            "theirs@test.local", self.subscribe(self.lot, self.colleague))
        Donor.objects.create(lot=self.lot, email="donor@test.local")
        SystemProperty.objects.create(
            owner=self.institution, uuid=uuid.uuid4(), value=DEVICE)
        self.lot.add(DEVICE)
        self.url = reverse("lot:beneficiary", args=[self.lot.pk])

    def create_user(self, email, **kwargs):
        kwargs.setdefault("institution", self.institution)
        return User.objects.create(email=email, **kwargs)

    def create_lot(self, name):
        return Lot.objects.create(
            name=name, owner=self.institution, type=self.tag)

    def subscribe(self, lot, user, type=Type.SHOP):
        return LotSubscription.objects.create(lot=lot, user=user, type=type)

    def create_beneficiary(self, email, shop):
        return Beneficiary.objects.create(lot=shop.lot, shop=shop, email=email)

    def assign(self, beneficiary, status=Status.INTERESTED):
        return DeviceBeneficiary.objects.create(
            beneficiary=beneficiary, device_id=DEVICE, status=status)

    def select_device(self):
        session = self.client.session
        session["devices"] = [DEVICE]
        session.save()

    def page(self, name, beneficiary, *args):
        return reverse(
            f"lot:{name}", args=[beneficiary.lot.pk, beneficiary.id, *args])

    def set_status(self, assigned, status):
        return self.client.post(
            self.page("devices_beneficiary", assigned.beneficiary), {
                "form-TOTAL_FORMS": 1, "form-INITIAL_FORMS": 1,
                "form-0-id": assigned.pk, "form-0-status": status.value})

    # --- who sees the participants

    def test_participants_seen_by_each_user(self):
        emails = {"mine@test.local", "theirs@test.local", "donor@test.local"}
        url = reverse("lot:participants", args=[self.lot.pk])
        for user, expected in (
                (self.admin, emails),
                (self.manager, emails),
                (self.shop_user, {"mine@test.local"}),
                (self.create_user("other@test.local"), set())):
            self.client.force_login(user)
            html = self.client.get(url).content.decode()
            self.assertEqual({e for e in emails if e in html}, expected, user)

    # --- who subscribes users, as a circuit manager sees all participants

    def subscribe_from_page(self, lot, email):
        return self.client.post(
            reverse("lot:subscription", args=[lot.pk]),
            {"user": email, "type": "circuit_manager"})

    def test_admins_and_circuit_managers_subscribe_users(self):
        url = reverse("lot:subscription", args=[self.lot.pk])
        for user in (self.admin, self.manager):
            email = f"new-{user.email}"
            self.client.force_login(user)
            self.assertContains(self.client.get(url), 'id="subscribe"')
            self.assertRedirects(self.subscribe_from_page(self.lot, email), url)
            self.assertTrue(
                self.lot.lotsubscription_set.filter(user__email=email).exists())

    def test_other_users_do_not_subscribe_anyone(self):
        # Neither a shop that leaves the lot to come back as circuit manager,
        # nor the circuit manager of another lot.
        lot = self.create_lot("L2")
        self.subscribe(lot, self.colleague, Type.CIRCUIT_MANAGER)
        self.client.force_login(self.shop_user)
        self.client.get(reverse(
            "lot:unsubscription", args=[self.lot.pk, self.mine.shop.pk]))
        for user in (self.shop_user, self.colleague):
            self.client.force_login(user)
            self.assertNotContains(
                self.client.get(reverse("lot:subscription", args=[self.lot.pk])),
                'id="subscribe"')
            response = self.subscribe_from_page(self.lot, self.shop_user.email)
            self.assertEqual(response.status_code, 404)
        self.assertFalse(self.lot.lotsubscription_set.filter(
            user=self.shop_user).exists())

    def test_admin_does_not_change_subscriptions_of_another_institution(self):
        other = Institution.objects.create(name="Other")
        admin = self.create_user(
            "other@test.local", institution=other, is_admin=True)
        before = set(self.lot.lotsubscription_set.values_list("pk", flat=True))
        self.client.force_login(admin)
        for response in (
                self.subscribe_from_page(self.lot, admin.email),
                self.client.get(reverse(
                    "lot:unsubscription", args=[self.lot.pk, self.mine.shop.pk]))):
            self.assertEqual(response.status_code, 404)
        self.assertEqual(
            set(self.lot.lotsubscription_set.values_list("pk", flat=True)), before)

    # --- who manages a beneficiary

    def assert_cannot_manage(self, beneficiary):
        assigned = self.assign(beneficiary)
        self.select_device()
        for url in (
                self.page("devices_beneficiary", beneficiary),
                self.page("add_device_beneficiary", beneficiary),
                self.page("del_device_beneficiary", beneficiary, DEVICE),
                self.page("del_beneficiary", beneficiary)):
            self.assertEqual(self.client.get(url).status_code, 404, url)
        self.assertEqual(
            self.set_status(assigned, Status.RETURNED).status_code, 404)
        assigned.refresh_from_db()
        self.assertEqual(assigned.status, Status.INTERESTED)

    def test_shop_cannot_manage_those_of_another_shop(self):
        self.client.force_login(self.shop_user)
        self.assert_cannot_manage(self.theirs)

    def test_admin_cannot_manage_those_of_another_institution(self):
        other = Institution.objects.create(name="Other")
        self.client.force_login(self.create_user(
            "other@test.local", institution=other, is_admin=True))
        self.assert_cannot_manage(self.mine)

    def test_shop_and_admin_manage_the_beneficiary(self):
        for user in (self.shop_user, self.admin):
            self.client.force_login(user)
            self.select_device()
            self.client.get(self.page("add_device_beneficiary", self.mine))
            assigned = DeviceBeneficiary.objects.get(beneficiary=self.mine)
            self.set_status(assigned, Status.CONFIRMED)
            assigned.refresh_from_db()
            self.assertEqual(assigned.status, Status.CONFIRMED)
            self.client.get(
                self.page("del_device_beneficiary", self.mine, DEVICE))
            self.assertFalse(DeviceBeneficiary.objects.exists())
        self.client.get(self.page("del_beneficiary", self.mine))
        self.assertEqual(Beneficiary.objects.get(), self.theirs)

    def test_same_email_as_a_beneficiary_of_another_shop(self):
        self.client.force_login(self.shop_user)
        self.select_device()
        self.client.post(self.url, {"beneficiary": self.theirs.email})
        assigned = DeviceBeneficiary.objects.get()
        self.assertNotEqual(assigned.beneficiary, self.theirs)
        self.assertEqual(assigned.beneficiary.shop.user, self.shop_user)

    # --- devices taken by others

    def taken_device_pages(self):
        """What is shown in each place telling that a device is taken."""
        returned = self.assign(self.mine, Status.RETURNED)
        self.select_device()
        yield self.client.get(self.url)
        yield self.client.post(self.url, {"beneficiary": self.mine.email}, follow=True)
        self.select_device()
        yield self.client.get(
            self.page("add_device_beneficiary", self.mine), follow=True)
        yield self.set_status(returned, Status.DELIVERED)
        yield self.client.get(self.page("devices_beneficiary", self.mine))

    def test_email_of_who_has_a_device_only_for_those_who_manage_it(self):
        # The device is also in another lot, where the shop is not.
        lot = self.create_lot("L2")
        lot.add(DEVICE)
        taken = self.create_beneficiary(
            "taken@test.local", self.subscribe(lot, self.colleague))
        self.assign(taken)
        self.client.force_login(self.shop_user)
        pages = [r.content.decode() for r in self.taken_device_pages()]
        self.assertNotIn("taken@test.local", "".join(pages))
        self.assertEqual(
            [i for i, html in enumerate(pages) if "another beneficiary" in html],
            [0, 1, 2, 4])
        # Nobody else gets the device meanwhile.
        self.assertEqual(
            DeviceBeneficiary.objects.exclude(status=Status.RETURNED).get().beneficiary,
            taken)

        DeviceBeneficiary.objects.filter(beneficiary=self.mine).delete()
        self.client.force_login(self.admin)
        pages = [r.content.decode() for r in self.taken_device_pages()]
        self.assertEqual(
            [i for i, html in enumerate(pages) if "taken@test.local" in html],
            [0, 1, 2, 4])

    # --- devices out of the lot

    def test_only_devices_of_the_lot_are_assigned(self):
        self.lot.remove(DEVICE)
        self.client.force_login(self.shop_user)
        self.select_device()
        self.assertEqual(
            self.client.get(self.url).context["devices_to_assign"], [])
        response = self.client.post(
            self.url, {"beneficiary": self.mine.email}, follow=True)
        self.assertContains(response, "not in this lot")
        self.select_device()
        response = self.client.get(
            self.page("add_device_beneficiary", self.mine), follow=True)
        self.assertContains(response, "not in this lot")
        self.assertFalse(DeviceBeneficiary.objects.exists())

    # --- who is told by email

    @override_settings(ENABLE_EMAIL=True)
    def test_other_shops_are_not_told(self):
        self.client.force_login(self.shop_user)

        def told():
            emails = {m.to[0] for m in mail.outbox} - {self.mine.email}
            mail.outbox.clear()
            return emails

        expected = {self.manager.email, self.shop_user.email}
        self.client.post(self.url, {"beneficiary": self.mine.email})
        self.assertEqual(told(), expected, "added")
        self.select_device()
        self.client.get(self.page("add_device_beneficiary", self.mine))
        self.assertEqual(told(), expected, "devices added")
        assigned = DeviceBeneficiary.objects.get()
        for status in (Status.CONFIRMED, Status.DELIVERED):
            self.set_status(assigned, status)
            self.assertEqual(told(), expected, status.label)
        self.client.post(self.page("accept_beneficiary", self.mine))
        self.assertEqual(told(), expected, "accepted")

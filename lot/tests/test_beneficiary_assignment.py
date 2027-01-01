import uuid

from django.http import QueryDict
from django.test import TestCase
from django.urls import reverse

from api.v1.utils import fetch_bulk_device_data
from device.services.query_builder import ProductQueryBuilder
from evidence.models import SystemProperty
from lot.models import (
    Beneficiary, DeviceBeneficiary, Lot, LotSubscription, LotTag,
)
from user.models import Institution, User


DEVICE = "ereuse24:aaaaaa"
Status = DeviceBeneficiary.Status


class BeneficiaryAssignmentTests(TestCase):

    def setUp(self):
        self.institution = Institution.objects.create(name="Inst")
        self.admin = self.create_user("admin@test.local", is_admin=True)
        self.shop_user = self.create_user("shop@test.local")
        self.lot = self.create_lot(self.institution)
        self.shop = LotSubscription.objects.create(
            lot=self.lot, user=self.shop_user, type=LotSubscription.Type.SHOP)
        SystemProperty.objects.create(
            owner=self.institution, uuid=uuid.uuid4(), value=DEVICE)
        self.url = reverse("lot:beneficiary", args=[self.lot.pk])

    def create_user(self, email, **kwargs):
        return User.objects.create(
            email=email, institution=self.institution, **kwargs)

    def create_lot(self, institution):
        tag = LotTag.objects.create(name="t", owner=institution)
        return Lot.objects.create(name="L", owner=institution, type=tag)

    def create_beneficiary(self, email="ana@test.local"):
        return Beneficiary.objects.create(
            lot=self.lot, shop=self.shop, email=email)

    def assign(self, beneficiary, status):
        return DeviceBeneficiary.objects.create(
            beneficiary=beneficiary, device_id=DEVICE, status=status)

    def select_device(self):
        session = self.client.session
        session["devices"] = [DEVICE]
        session.save()

    # --- who can add beneficiaries

    def test_admin_adds_beneficiary_without_being_shop(self):
        self.client.force_login(self.admin)
        response = self.client.post(self.url, {"beneficiary": "ana@test.local"})
        self.assertRedirects(response, self.url)
        self.assertIsNone(Beneficiary.objects.get().shop)
        self.assertContains(self.client.get(self.url), "ana@test.local")

    def test_shop_adds_beneficiary(self):
        self.client.force_login(self.shop_user)
        self.client.post(self.url, {"beneficiary": "ana@test.local"})
        self.assertEqual(Beneficiary.objects.get().shop, self.shop)

    def test_other_users_cannot_add_beneficiaries(self):
        self.client.force_login(self.create_user("other@test.local"))
        response = self.client.post(self.url, {"beneficiary": "ana@test.local"})
        self.assertEqual(response.status_code, 404)
        self.assertFalse(Beneficiary.objects.exists())

    def test_admin_cannot_add_to_a_lot_of_another_institution(self):
        lot = self.create_lot(Institution.objects.create(name="Other"))
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("lot:beneficiary", args=[lot.pk]),
            {"beneficiary": "ana@test.local"})
        self.assertEqual(response.status_code, 404)
        self.assertFalse(Beneficiary.objects.exists())

    def test_tab_and_button_only_for_those_who_can_add_beneficiaries(self):
        self.lot.add(DEVICE)
        lot_page = reverse("dashboard:lot", args=[self.lot.pk])
        other = self.create_user("other@test.local")
        for user, visible in (
                (self.admin, True), (self.shop_user, True), (other, False)):
            self.client.force_login(user)
            html = self.client.get(lot_page).content.decode()
            for element in (f'href="{self.url}"', f'value="{self.url}"'):
                with self.subTest(user=user.email, element=element):
                    self.assertEqual(element in html, visible)

    def test_no_button_outside_a_lot(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("dashboard:all_device"))
        self.assertNotContains(response, 'id="add-beneficiary-button"')

    # --- unsubscribing the shop

    def test_unsubscribing_the_shop_keeps_its_beneficiaries(self):
        beneficiary = self.create_beneficiary()
        self.assign(beneficiary, Status.DELIVERED)
        self.client.force_login(self.admin)
        self.client.get(
            reverse("lot:unsubscription", args=[self.lot.pk, self.shop.pk]))
        self.assertFalse(LotSubscription.objects.exists())
        beneficiary.refresh_from_db()
        self.assertIsNone(beneficiary.shop)
        self.assertEqual(DeviceBeneficiary.objects.count(), 1)
        self.assertContains(self.client.get(self.url), "ana@test.local")

    # --- adding an existing beneficiary again

    def test_existing_beneficiary_gets_the_selected_devices(self):
        self.lot.add(DEVICE)
        beneficiary = self.create_beneficiary()
        self.client.force_login(self.shop_user)
        self.select_device()
        self.client.post(self.url, {"beneficiary": beneficiary.email})
        self.assertEqual(Beneficiary.objects.count(), 1)
        assigned = DeviceBeneficiary.objects.get()
        self.assertEqual(assigned.beneficiary, beneficiary)
        self.assertEqual(assigned.device_id, DEVICE)

    # --- accepting the agreement

    def test_opening_the_accept_link_does_not_accept(self):
        beneficiary = self.create_beneficiary()
        args = [self.lot.pk, beneficiary.id]
        agreement = reverse("lot:agreement_beneficiary", args=args)
        response = self.client.get(reverse("lot:accept_beneficiary", args=args))
        self.assertRedirects(response, agreement)
        beneficiary.refresh_from_db()
        self.assertIsNone(beneficiary.sign_conditions)

    def test_accept_once(self):
        beneficiary = self.create_beneficiary()
        args = [self.lot.pk, beneficiary.id]
        accept = reverse("lot:accept_beneficiary", args=args)
        agreement = reverse("lot:agreement_beneficiary", args=args)
        self.assertContains(
            self.client.get(agreement), f'<form method="post" action="{accept}">')
        self.assertRedirects(
            self.client.post(accept), reverse("lot:web_beneficiary", args=args))
        beneficiary.refresh_from_db()
        signed = beneficiary.sign_conditions
        self.assertIsNotNone(signed)
        self.client.post(accept)
        beneficiary.refresh_from_db()
        self.assertEqual(beneficiary.sign_conditions, signed)

    # --- status of a device returned and assigned again

    def list_status(self):
        device = ProductQueryBuilder(self.institution, QueryDict()).build_queryset([DEVICE]).get()
        return device.beneficiary_status_annotated

    def api_status(self):
        return fetch_bulk_device_data([DEVICE], self.institution, self.lot)[1][DEVICE]

    def test_status_is_that_of_the_current_assignment(self):
        self.assign(self.create_beneficiary(), Status.RETURNED)
        self.assertEqual(self.list_status(), Status.RETURNED)
        self.assertEqual(self.api_status(), str(Status.RETURNED.label))

        # Neither the highest status, nor the first or the last assignment.
        self.assign(self.create_beneficiary("pau@test.local"), Status.CONFIRMED)
        self.assign(self.create_beneficiary("mar@test.local"), Status.RETURNED)
        self.assertEqual(self.list_status(), Status.CONFIRMED)
        self.assertEqual(self.api_status(), str(Status.CONFIRMED.label))

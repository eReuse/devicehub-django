# Tests for the questions to the donor of an incoming lot: how the devices
# are handed over (products or waste), data erasure and, for waste, who hands
# it over, as e-RAEE needs it.

from django.core.exceptions import ValidationError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from device.tests.test_device_type import make_admin, make_institution, make_user
from eraee.models import DonorWasteDeclaration, InstitutionWasteRegistration
from eraee.tests.test_eraee import VALID_REGISTRATION
from lot.models import Donor, Lot, LotSubscription, LotTag

PRODUCT_ANSWERS = {
    'handover': 'product',
    'data_erasure': 'certified',
}

WASTE_ANSWERS = {
    'handover': 'waste',
    'data_erasure': 'receiver',
    'nif': 'b00000000',
    'name': 'Empresa donante SL',
    'depositor_type': '05',  # producer of professional WEEE
    'province_code': '08',
    'estimated_units': '40',
    'estimated_weight_kg': '90.5',
}


def make_lot_with_donor(institution, email="donor@test.com"):
    tag = LotTag.objects.create(name="Entrada", owner=institution)
    lot = Lot.objects.create(name="Donación", owner=institution, type=tag)
    donor = Donor.objects.create(lot=lot, email=email)
    return lot, donor


def enable_eraee(institution):
    values = {k: v for k, v in VALID_REGISTRATION.items() if k != 'enabled'}
    InstitutionWasteRegistration.objects.create(
        institution=institution, enabled=True, **values)


class DonorWasteDeclarationModelTest(TestCase):

    def setUp(self):
        self.institution = make_institution()
        _lot, self.donor = make_lot_with_donor(self.institution)

    def declaration(self, **values):
        return DonorWasteDeclaration(donor=self.donor, **values)

    def test_product_needs_no_waste_details(self):
        self.declaration(**PRODUCT_ANSWERS).full_clean()

    def test_waste_needs_who_hands_it_over(self):
        with self.assertRaises(ValidationError) as cm:
            self.declaration(handover='waste', data_erasure='erased').full_clean()
        self.assertEqual(
            set(cm.exception.message_dict),
            {'nif', 'name', 'depositor_type', 'province_code'})

    def test_unknown_codes(self):
        answers = dict(WASTE_ANSWERS, depositor_type='99', province_code='77')
        answers.pop('estimated_units')
        with self.assertRaises(ValidationError) as cm:
            self.declaration(**answers).full_clean()
        self.assertEqual(set(cm.exception.message_dict), {'depositor_type', 'province_code'})

    def test_nif_is_normalized(self):
        declaration = self.declaration(**dict(WASTE_ANSWERS, nif=' b00000000 '))
        declaration.full_clean()
        self.assertEqual(declaration.nif, 'B00000000')


@override_settings(ERAEE_ENABLED=True)
class DonorAnswerViewTest(TestCase):
    """The donor web page: no login, the link is the credential."""

    def setUp(self):
        self.institution = make_institution()
        enable_eraee(self.institution)
        self.lot, self.donor = make_lot_with_donor(self.institution)
        self.client = Client()
        self.url = reverse('eraee:donor_answer', args=[self.lot.pk, self.donor.id])
        self.web = reverse('lot:web_donor', args=[self.lot.pk, self.donor.id])

    def test_donor_web_accept_asks_the_questions(self):
        r = self.client.post(self.web, {'accept': '', 'comment': 'Todo bien'})
        self.assertRedirects(r, self.url, fetch_redirect_response=False)
        self.donor.refresh_from_db()
        self.assertIsNone(self.donor.reconciliation)
        self.assertEqual(self.donor.comment, 'Todo bien')

    def test_donor_web_unchanged_without_eraee(self):
        self.institution.waste_registration.delete()
        r = self.client.post(self.web, {'accept': ''})
        self.assertRedirects(r, self.web, fetch_redirect_response=False)
        self.donor.refresh_from_db()
        self.assertIsNotNone(self.donor.reconciliation)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    @override_settings(ERAEE_ENABLED=False)
    def test_flag_off(self):
        self.client.post(self.web, {'accept': ''})
        self.donor.refresh_from_db()
        self.assertIsNotNone(self.donor.reconciliation)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_get(self):
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'name="handover"')
        self.assertContains(r, 'name="data_erasure"')
        # The donor has to choose: no empty radio button.
        self.assertNotContains(r, 'name="handover" value=""')

    def test_answer_then_accept(self):
        r = self.client.post(self.url, WASTE_ANSWERS)
        self.assertRedirects(r, self.web, fetch_redirect_response=False)
        declaration = DonorWasteDeclaration.objects.get(donor=self.donor)
        self.assertTrue(declaration.is_waste)
        self.assertIsNotNone(declaration.answered_at)
        self.assertEqual(declaration.estimated_units, 40)

        # The usual acceptance follows.
        self.donor.refresh_from_db()
        self.assertIsNotNone(self.donor.reconciliation)

    def test_invalid_answers_are_not_saved(self):
        r = self.client.post(self.url, {'handover': 'waste', 'data_erasure': 'erased'})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(DonorWasteDeclaration.objects.exists())
        self.assertContains(r, "Required when the devices are handed over as waste.")

    def test_accepted_lot_cannot_change_answers(self):
        Donor.objects.filter(id=self.donor.id).update(reconciliation=timezone.now())
        r = self.client.post(self.url, PRODUCT_ANSWERS)
        self.assertRedirects(r, self.web, fetch_redirect_response=False)
        self.assertFalse(DonorWasteDeclaration.objects.exists())

    def test_wrong_lot(self):
        url = reverse('eraee:donor_answer', args=[self.lot.pk + 1, self.donor.id])
        self.assertEqual(self.client.get(url).status_code, 404)


@override_settings(ERAEE_ENABLED=True)
class DonorDeclarationViewTest(TestCase):
    """The donor's answers from the lot, for the organization."""

    def setUp(self):
        self.institution = make_institution()
        enable_eraee(self.institution)
        make_admin(self.institution)
        make_user(self.institution)
        self.lot, self.donor = make_lot_with_donor(self.institution)
        self.client = Client()
        self.client.login(email="admin@test.com", password="pass1234")
        self.url = reverse('eraee:donor_declaration', args=[self.lot.pk])

    def test_donor_page_shows_the_answers(self):
        donor_page = reverse('lot:del_donor', args=[self.lot.pk])
        r = self.client.get(donor_page)
        self.assertContains(r, "The donor has not answered yet.")
        self.assertContains(r, self.url)

        DonorWasteDeclaration.objects.create(donor=self.donor, **dict(
            WASTE_ANSWERS, estimated_units=40))
        r = self.client.get(donor_page)
        self.assertContains(r, "Empresa donante SL")
        self.assertContains(r, "Productor de RAEE profesional")
        self.assertContains(r, "Filled in by the organization.")

    def test_organization_fills_in(self):
        self.assertEqual(self.client.get(self.url).status_code, 200)
        r = self.client.post(self.url, PRODUCT_ANSWERS)
        self.assertRedirects(r, reverse('lot:del_donor', args=[self.lot.pk]),
                             fetch_redirect_response=False)
        declaration = self.donor.waste_declaration
        self.assertFalse(declaration.is_waste)
        # Not the donor's answer.
        self.assertIsNone(declaration.answered_at)

    def test_organization_corrects(self):
        DonorWasteDeclaration.objects.create(donor=self.donor, **PRODUCT_ANSWERS)
        self.client.post(self.url, WASTE_ANSWERS)
        self.assertTrue(DonorWasteDeclaration.objects.get(donor=self.donor).is_waste)

    def test_user_not_authorized_to_declare(self):
        self.client.login(email="user@test.com", password="pass1234")
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, PRODUCT_ANSWERS).status_code, 403)
        self.assertFalse(DonorWasteDeclaration.objects.exists())

    def test_circuit_manager_sees_answers_but_cannot_correct(self):
        user = self.institution.users.get(email="user@test.com")
        LotSubscription.objects.create(
            lot=self.lot, user=user, type=LotSubscription.Type.CIRCUIT_MANAGER)
        self.client.login(email="user@test.com", password="pass1234")
        r = self.client.get(reverse('lot:del_donor', args=[self.lot.pk]))
        self.assertContains(r, "Donor answers")
        self.assertNotContains(r, self.url)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_authorized_user_corrects(self):
        user = self.institution.users.get(email="user@test.com")
        self.institution.waste_registration.declarants.add(user)
        self.client.login(email="user@test.com", password="pass1234")
        r = self.client.post(self.url, WASTE_ANSWERS)
        self.assertEqual(r.status_code, 302)
        self.assertTrue(self.donor.waste_declaration.is_waste)

    def test_lot_of_another_organization(self):
        other = make_institution("Other")
        enable_eraee(other)
        lot, _donor = make_lot_with_donor(other)
        url = reverse('eraee:donor_declaration', args=[lot.pk])
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_anonymous(self):
        self.client.logout()
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 302)
        self.assertFalse(DonorWasteDeclaration.objects.exists())

    def test_without_eraee(self):
        self.institution.waste_registration.delete()
        self.assertEqual(self.client.get(self.url).status_code, 404)
        r = self.client.get(reverse('lot:del_donor', args=[self.lot.pk]))
        self.assertNotContains(r, self.url)


@override_settings(ERAEE_ENABLED=True)
class DeclarantsTest(TestCase):
    """Who may prepare and send e-RAEE declarations."""

    def setUp(self):
        self.institution = make_institution()
        self.institution.country = 'ES'
        self.institution.registered_id = 'G00000000'
        self.institution.save()
        enable_eraee(self.institution)
        self.admin = make_admin(self.institution)
        self.user = make_user(self.institution)
        self.client = Client()
        self.client.login(email="admin@test.com", password="pass1234")
        self.url = reverse('eraee:registration')

    def can_declare(self, user):
        return InstitutionWasteRegistration.can_declare(user)

    def test_admins_and_authorized_users(self):
        self.assertTrue(self.can_declare(self.admin))
        self.assertFalse(self.can_declare(self.user))
        self.institution.waste_registration.declarants.add(self.user)
        self.assertTrue(self.can_declare(self.user))

    def test_nobody_without_active_registration(self):
        registration = self.institution.waste_registration
        registration.declarants.add(self.user)
        registration.enabled = False
        registration.save()
        self.assertFalse(self.can_declare(self.admin))
        self.assertFalse(self.can_declare(self.user))
        with override_settings(ERAEE_ENABLED=False):
            registration.enabled = True
            registration.save()
            self.assertFalse(self.can_declare(self.admin))

    def test_admin_authorizes_users(self):
        r = self.client.get(self.url)
        self.assertContains(r, self.user.email)
        # Admins are not offered: they can always declare.
        offered = r.context['form'].fields['declarants'].queryset
        self.assertEqual(list(offered), [self.user])

        r = self.client.post(self.url, dict(VALID_REGISTRATION, declarants=[self.user.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(self.can_declare(self.user))

        r = self.client.post(self.url, VALID_REGISTRATION)
        self.assertFalse(self.can_declare(self.user))

    def test_users_of_another_organization_cannot_be_authorized(self):
        stranger = make_user(make_institution("Other"), email="stranger@test.com")
        r = self.client.post(self.url, dict(VALID_REGISTRATION, declarants=[stranger.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(self.institution.waste_registration.declarants.exists())

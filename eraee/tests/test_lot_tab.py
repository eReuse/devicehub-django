# Tests for the e-RAEE tab of a lot: the details of the movement, the
# validation and the sheet to type into the e-RAEE web site.

import csv
from io import BytesIO, StringIO

from django.test import Client
from django.urls import reverse
from openpyxl import load_workbook

from device.tests.test_device_type import make_admin, make_institution, make_user
from eraee.models import DonorWasteDeclaration, LotWasteMovement
from eraee.tests.test_donor import WASTE_ANSWERS, enable_eraee, make_lot_with_donor
from eraee.tests.test_report import ENTRY, ReportTestCase

ENTRY_FORM = dict(ENTRY, is_waste='on')


class LotEraeeTabTest(ReportTestCase):

    def setUp(self):
        super().setUp()
        make_admin(self.institution)
        self.user = make_user(self.institution)
        self.client = Client()
        self.client.login(email="admin@test.com", password="pass1234")
        self.url = reverse('eraee:lot', args=[self.lot.pk])

    def test_tab_in_lot_pages(self):
        r = self.client.get(reverse('lot:properties', args=[self.lot.pk]))
        self.assertContains(r, self.url)
        self.institution.waste_registration.delete()
        r = self.client.get(reverse('lot:properties', args=[self.lot.pk]))
        self.assertNotContains(r, self.url)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_proposed_from_donor(self):
        DonorWasteDeclaration.objects.create(donor=self.donor, **dict(WASTE_ANSWERS, estimated_units=4))
        self.add(n=2)
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['form'].initial['counterparty_nif'], 'b00000000')
        self.assertContains(r, "The e-RAEE details of the movement are not saved yet.")
        self.assertContains(r, "The donor said about 4 devices and the lot has 2.")
        self.assertFalse(LotWasteMovement.objects.exists())

    def test_save_then_ready(self):
        self.add(n=2)
        r = self.client.post(self.url, ENTRY_FORM)
        self.assertRedirects(r, self.url, fetch_redirect_response=False)
        movement = self.lot.waste_movement
        self.assertEqual(movement.counterparty_nif, 'B00000000')

        r = self.client.get(self.url)
        self.assertEqual(r.context['errors'], [])
        self.assertContains(r, "Ready to declare.")
        self.assertContains(r, '?_export=xlsx')
        self.assertEqual(len(r.context['grouped']), 1)

    def test_invalid_form_is_not_saved(self):
        r = self.client.post(self.url, dict(ENTRY_FORM, depositor_type='99'))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(LotWasteMovement.objects.exists())

    def test_export_xlsx(self):
        self.add(n=2)
        self.add('monitor', manufacturer='Samsung')
        self.movement()
        r = self.client.get(self.url, {'_export': 'xlsx'})
        self.assertEqual(r.status_code, 200)
        # make_lot_with_donor names the lot "Donación".
        self.assertIn('attachment; filename="eraee_Donacion_', r['Content-Disposition'])
        wb = load_workbook(BytesIO(r.content))
        self.assertEqual(wb.sheetnames, ['Movement', 'e-RAEE lines', 'Devices', 'Validation'])
        movement = {row[0]: row[1] for row in wb['Movement'].iter_rows(values_only=True)}
        self.assertEqual(movement['Legal name'], 'Empresa donante SL')
        self.assertEqual(movement['Operation at the facility'], 'R1401 · Preparación para la reutilización')
        lines = list(wb['e-RAEE lines'].iter_rows(values_only=True))
        self.assertEqual(len(lines), 3)  # header and two lines
        self.assertTrue(lines[2][0].startswith('20013662'))
        self.assertEqual(lines[2][5], 2)
        self.assertEqual(len(list(wb['Devices'].iter_rows())), 4)

    def test_export_csv(self):
        self.add(n=2)
        self.movement()
        r = self.client.get(self.url, {'_export': 'csv'})
        self.assertEqual(r.status_code, 200)
        rows = list(csv.reader(StringIO(r.content.decode())))
        self.assertEqual(rows[0][0], 'LER-RAEE code')
        self.assertEqual(len(rows), 2)

    def test_no_export_with_errors(self):
        self.add(n=2)
        r = self.client.get(self.url, {'_export': 'xlsx'})
        self.assertRedirects(r, self.url, fetch_redirect_response=False)

    def test_user_not_authorized_to_declare(self):
        self.add()
        self.movement()
        self.client.login(email="user@test.com", password="pass1234")
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.context['form'].fields['counterparty_nif'].disabled)
        self.assertNotContains(r, '?_export=xlsx')
        self.assertEqual(self.client.post(self.url, ENTRY_FORM).status_code, 403)
        self.assertEqual(self.client.get(self.url, {'_export': 'xlsx'}).status_code, 403)

        self.institution.waste_registration.declarants.add(self.user)
        self.assertEqual(self.client.get(self.url, {'_export': 'xlsx'}).status_code, 200)

    def test_lot_of_another_organization(self):
        other = make_institution("Other")
        enable_eraee(other)
        lot, _donor = make_lot_with_donor(other)
        self.assertEqual(self.client.get(reverse('eraee:lot', args=[lot.pk])).status_code, 404)

    def test_anonymous(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.assertEqual(self.client.post(self.url, ENTRY_FORM).status_code, 302)
        self.assertFalse(LotWasteMovement.objects.exists())

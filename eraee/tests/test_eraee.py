# Tests for the e-RAEE data of phase 1: catalogs, the organization's
# registration as a waste manager and the e-RAEE codes of product types.
# The catalogs are loaded by the 0002 data migration, so real codes exist.

import csv
import tempfile
from decimal import Decimal
from pathlib import Path

from django.core.exceptions import ValidationError
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from device.models import DeviceType
from device.tests.test_device_type import make_admin, make_institution, make_user
from eraee.catalog_loader import load_catalog
from eraee.models import (
    DeviceTypeWasteMapping,
    InstitutionWasteRegistration,
    WasteCatalogEntry,
)

Catalog = WasteCatalogEntry.Catalog

# A Barcelona preparation for reuse centre.
VALID_REGISTRATION = {
    'enabled': 'on',
    'nima': '0800000001',
    'registration_number': '09G04000000000001',
    'registration_type': 'G04',
    'center_type': '04',
    'ccaa_code': '09',
    'province_code': '08',
    'municipality_code': '080193',  # Barcelona
    'default_entry_operation': 'R1401',
}

LAPTOP = {
    'use': 'D',
    'ler_raee': '20013662',  # small IT, no hazardous components, household
    'eraee_device_type': '',
    'default_unit_weight_kg': '2.2',
    'reuse_product': '02106',  # laptops, household
    'treatment_group': '16',
}


def first_code(catalog):
    return WasteCatalogEntry.entries(catalog).values_list('code', flat=True).first()


class CatalogTest(TestCase):

    def test_migration_loaded_catalogs(self):
        for catalog in Catalog.values:
            self.assertTrue(
                WasteCatalogEntry.entries(catalog).exists(), f"{catalog} is empty")
        self.assertEqual(WasteCatalogEntry.get(Catalog.OPERATION, 'R1401').code, 'R1401')
        self.assertEqual(WasteCatalogEntry.get(Catalog.LER_RAEE, '20013662').use, 'D')
        self.assertEqual(WasteCatalogEntry.get(Catalog.LER_RAEE, '16021462').use, 'P')
        barcelona = WasteCatalogEntry.get(Catalog.MUNICIPALITY, '080193')
        self.assertEqual(barcelona.parent_code, '08')

    def write_csv(self, directory, rows):
        path = Path(directory) / 'brand.csv'
        with open(path, 'w', newline='', encoding='utf-8') as f:
            w = csv.writer(f)
            w.writerow(['code', 'label', 'parent_code', 'use'])
            w.writerows(rows)
        return path

    def test_reload_is_idempotent_and_deactivates_removed_codes(self):
        with tempfile.TemporaryDirectory() as d:
            path = self.write_csv(d, [['01', 'AEG', '', ''], ['XX', 'New brand', '', '']])
            before = WasteCatalogEntry.entries(Catalog.BRAND).count()
            created, updated, deactivated = load_catalog(WasteCatalogEntry, 'brand', path)
            self.assertEqual(created, 1)
            self.assertEqual(deactivated, before - 1)
            self.assertEqual(WasteCatalogEntry.entries(Catalog.BRAND).count(), 2)
            # Deactivated, not deleted.
            self.assertFalse(WasteCatalogEntry.is_valid(Catalog.BRAND, '02'))
            self.assertTrue(WasteCatalogEntry.objects.filter(catalog='brand', code='02').exists())

            self.assertEqual(load_catalog(WasteCatalogEntry, 'brand', path), (0, 0, 0))

            path = self.write_csv(d, [['01', 'AEG renamed', '', ''], ['02', 'ARISTON', '', '']])
            created, updated, deactivated = load_catalog(WasteCatalogEntry, 'brand', path)
            self.assertEqual((created, updated, deactivated), (0, 2, 1))
            self.assertTrue(WasteCatalogEntry.is_valid(Catalog.BRAND, '02'))
            self.assertEqual(WasteCatalogEntry.get(Catalog.BRAND, '01').label, 'AEG renamed')


class RegistrationModelTest(TestCase):

    def setUp(self):
        self.institution = make_institution()

    def registration(self, **overrides):
        values = {k: v for k, v in VALID_REGISTRATION.items() if k != 'enabled'}
        values.update(overrides)
        return InstitutionWasteRegistration(institution=self.institution, **values)

    def test_valid(self):
        self.registration(enabled=True).full_clean()

    def test_unknown_code(self):
        with self.assertRaises(ValidationError) as cm:
            self.registration(registration_type='ZZZ').full_clean()
        self.assertIn('registration_type', cm.exception.message_dict)

    def test_municipality_outside_province(self):
        with self.assertRaises(ValidationError) as cm:
            self.registration(municipality_code='280796').full_clean()  # Madrid
        self.assertIn('municipality_code', cm.exception.message_dict)

    def test_nima_format_and_province(self):
        with self.assertRaises(ValidationError) as cm:
            self.registration(nima='12345').full_clean()
        self.assertIn('nima', cm.exception.message_dict)
        with self.assertRaises(ValidationError) as cm:
            self.registration(nima='2800000001').full_clean()
        self.assertIn('nima', cm.exception.message_dict)

    def test_registration_number_must_match_ccaa_and_type(self):
        with self.assertRaises(ValidationError) as cm:
            self.registration(registration_number='13G04000000000001').full_clean()
        self.assertIn('registration_number', cm.exception.message_dict)
        with self.assertRaises(ValidationError) as cm:
            self.registration(registration_number='09G05000000000001').full_clean()
        self.assertIn('registration_number', cm.exception.message_dict)
        # Free-form numbers of regions that did not adopt the pattern.
        self.registration(registration_number='GRC-123/2020').full_clean()

    def test_enabled_requires_every_field(self):
        r = InstitutionWasteRegistration(institution=self.institution, enabled=True)
        with self.assertRaises(ValidationError) as cm:
            r.full_clean()
        self.assertIn('nima', cm.exception.message_dict)
        # Disabled, an incomplete registration can be saved as a draft.
        InstitutionWasteRegistration(institution=self.institution).full_clean()

    def test_missing_includes_organization_profile(self):
        r = self.registration()
        missing = [str(m) for m in r.missing()]
        self.assertTrue(any('Spain' in m for m in missing))
        self.assertTrue(any('NIF' in m for m in missing))
        self.institution.country = 'ES'
        self.institution.registered_id = 'G00000000'
        self.assertEqual(r.missing(), [])


class MappingModelTest(TestCase):

    def setUp(self):
        self.institution = make_institution()
        self.dt = DeviceType.objects.create(institution=self.institution, name="Laptop")

    def mapping(self, **overrides):
        values = dict(LAPTOP, eraee_device_type=first_code(Catalog.DEVICE_TYPE))
        values['default_unit_weight_kg'] = Decimal('2.2')
        values.update(overrides)
        return DeviceTypeWasteMapping(device_type=self.dt, **values)

    def test_valid_and_complete(self):
        m = self.mapping()
        m.full_clean()
        self.assertTrue(m.is_complete)

    def test_appliance_type_and_use_go_together(self):
        # e-RAEE errors 1000000041 / 1000000042
        with self.assertRaises(ValidationError) as cm:
            self.mapping(use='', ler_raee='', reuse_product='').full_clean()
        self.assertIn('use', cm.exception.message_dict)
        with self.assertRaises(ValidationError) as cm:
            self.mapping(eraee_device_type='').full_clean()
        self.assertIn('eraee_device_type', cm.exception.message_dict)

    def test_codes_must_match_use(self):
        with self.assertRaises(ValidationError) as cm:
            self.mapping(ler_raee='16021462').full_clean()  # professional
        self.assertIn('ler_raee', cm.exception.message_dict)
        with self.assertRaises(ValidationError) as cm:
            self.mapping(reuse_product='04075').full_clean()  # professional
        self.assertIn('reuse_product', cm.exception.message_dict)

    def test_empty_mapping_is_valid(self):
        DeviceTypeWasteMapping(device_type=self.dt).full_clean()


@override_settings(ERAEE_ENABLED=True)
class RegistrationViewTest(TestCase):

    def setUp(self):
        self.institution = make_institution()
        self.institution.country = 'ES'
        self.institution.registered_id = 'G00000000'
        self.institution.save()
        make_admin(self.institution)
        make_user(self.institution)
        self.client = Client()
        self.client.login(email="admin@test.com", password="pass1234")
        self.url = reverse('eraee:registration')

    def test_get_creates_draft(self):
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(InstitutionWasteRegistration.objects.filter(
            institution=self.institution, enabled=False).exists())

    def test_post(self):
        r = self.client.post(self.url, VALID_REGISTRATION)
        self.assertEqual(r.status_code, 302)
        reg = self.institution.waste_registration
        self.assertTrue(reg.enabled)
        self.assertEqual(reg.municipality_code, '080193')

    def test_post_invalid_keeps_data(self):
        data = dict(VALID_REGISTRATION, nima='1')
        r = self.client.post(self.url, data)
        self.assertEqual(r.status_code, 200)
        self.assertIn('nima', r.context['form'].errors)
        # The municipalities of the posted province are still offered.
        choices = dict(r.context['form'].fields['municipality_code'].choices)
        self.assertIn('080193', choices)
        # The status describes what is saved, not the rejected values.
        self.assertTrue(r.context['missing'])

    def test_municipality_catalog(self):
        r = self.client.get(reverse('eraee:catalog', args=['municipality']), {'parent': '08'})
        codes = [m['code'] for m in r.json()['results']]
        self.assertIn('080193', codes)
        self.assertTrue(all(c.startswith('08') for c in codes))
        r = self.client.get(reverse('eraee:catalog', args=['brand']))
        self.assertEqual(r.status_code, 404)

    def test_non_admin_cannot_read_or_write(self):
        client = Client()
        client.login(email="user@test.com", password="pass1234")
        self.assertEqual(client.get(self.url).status_code, 403)
        self.assertEqual(client.post(self.url, VALID_REGISTRATION).status_code, 403)
        self.assertFalse(InstitutionWasteRegistration.objects.filter(enabled=True).exists())

    def test_admin_panel_links_here(self):
        r = self.client.get(reverse('admin:panel'))
        self.assertContains(r, self.url)

    @override_settings(ERAEE_ENABLED=False)
    def test_disabled_instance(self):
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.get(reverse('eraee:device_types')).status_code, 404)
        r = self.client.get(reverse('admin:panel'))
        self.assertNotContains(r, self.url)


@override_settings(ERAEE_ENABLED=True)
class DeviceTypeMappingViewTest(TestCase):

    def setUp(self):
        self.institution = make_institution()
        make_admin(self.institution)
        self.client = Client()
        self.client.login(email="admin@test.com", password="pass1234")
        self.laptop = DeviceType.objects.create(institution=self.institution, name="Laptop")
        self.chair = DeviceType.objects.create(institution=self.institution, name="Chair")
        other = make_institution("Other Org")
        self.foreign = DeviceType.objects.create(institution=other, name="Laptop")
        self.url = reverse('eraee:device_types')
        self.device_type_code = first_code(Catalog.DEVICE_TYPE)

    def post_data(self, laptop=None, chair=None):
        data = {}
        for dt, values in ((self.laptop, laptop or {}), (self.chair, chair or {})):
            for field in LAPTOP:
                data[f'type-{dt.pk}-{field}'] = values.get(field, '')
        return data

    def test_lists_only_own_types(self):
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        listed = [dt.pk for dt, _form in r.context['rows']]
        self.assertEqual(listed, [self.laptop.pk, self.chair.pk])

    def test_save_skips_empty_types(self):
        laptop = dict(LAPTOP, eraee_device_type=self.device_type_code)
        r = self.client.post(self.url, self.post_data(laptop=laptop))
        self.assertEqual(r.status_code, 302)
        m = DeviceTypeWasteMapping.objects.get()
        self.assertEqual(m.device_type, self.laptop)
        self.assertEqual(m.ler_raee, '20013662')
        self.assertTrue(m.is_complete)

        # Emptying a type removes its mapping.
        self.client.post(self.url, self.post_data())
        self.assertFalse(DeviceTypeWasteMapping.objects.exists())

    def test_one_invalid_type_saves_nothing(self):
        laptop = dict(LAPTOP, eraee_device_type=self.device_type_code)
        chair = {'use': 'D', 'ler_raee': '16021462'}  # professional code
        r = self.client.post(self.url, self.post_data(laptop=laptop, chair=chair))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(DeviceTypeWasteMapping.objects.exists())

    def test_product_types_panel_links_here(self):
        r = self.client.get(reverse('admin:devicetypes_panel'))
        self.assertContains(r, self.url)

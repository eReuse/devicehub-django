# Tests for eraee/report.py: the devices of a lot with their e-RAEE codes and
# weights, the lines to declare and what has to be fixed before declaring.

from decimal import Decimal

from django.test import TestCase, override_settings
from django.utils import timezone

from device.models import DeviceType
from device.product_cache import ProductCache
from device.tests.test_device_type import make_institution
from eraee import report
from eraee.models import DeviceTypeWasteMapping, DonorWasteDeclaration, LotWasteMovement
from eraee.tests.test_donor import WASTE_ANSWERS, enable_eraee, make_lot_with_donor
from evidence.models import UserProperty

LAPTOP_CODES = {
    'use': 'D', 'ler_raee': '20013662', 'eraee_device_type': '103',
    'reuse_product': '02106', 'treatment_group': '16',
    'default_unit_weight_kg': Decimal('2.2'),
}
MONITOR_CODES = {
    'use': 'D', 'ler_raee': '20013522', 'eraee_device_type': '43',
    'reuse_product': '02103', 'treatment_group': '16',
    'default_unit_weight_kg': Decimal('4'),
}

# A complete entry from a company that hands over its own equipment.
ENTRY = {
    'direction': 'in', 'is_waste': True, 'depositor_type': '05',
    'counterparty_nif': 'B00000000', 'counterparty_name': 'Empresa donante SL',
    'counterparty_province_code': '08', 'delivery_notes': 'ALB-1',
}


def codes(line):
    return {k: v for k, v in vars(line).items()
            if k in ('ler_raee', 'eraee_device_type', 'use', 'reuse_product', 'treatment_group') and v}


def messages(issues, level=None):
    return [i.message for i in issues if level is None or i.level == level]


@override_settings(ERAEE_ENABLED=True)
class ReportTestCase(TestCase):

    def setUp(self):
        self.institution = make_institution()
        self.institution.country = 'ES'
        self.institution.registered_id = 'G00000000'
        self.institution.save()
        enable_eraee(self.institution)
        self.lot, self.donor = make_lot_with_donor(self.institution)
        self.laptop = DeviceType.objects.create(institution=self.institution, name='Laptop')
        self.monitor = DeviceType.objects.create(institution=self.institution, name='Monitor')
        DeviceTypeWasteMapping.objects.create(device_type=self.laptop, **LAPTOP_CODES)
        DeviceTypeWasteMapping.objects.create(device_type=self.monitor, **MONITOR_CODES)
        self.count = 0

    def add(self, type='laptop', manufacturer='HP', serial=None, n=1):
        """Add ``n`` devices to the lot, as they would be after a snapshot."""
        roots = []
        for _ in range(n):
            self.count += 1
            root = f"ereuse24:{self.count:06x}"
            ProductCache.objects.create(
                owner=self.institution, root=root, shortid=f"D{self.count:05d}",
                type=type, manufacturer=manufacturer,
                serial=f"SN{self.count}" if serial is None else serial,
            )
            self.lot.devicelot_set.create(device_id=root)
            roots.append(root)
        return roots

    def movement(self, **values):
        return LotWasteMovement.objects.create(lot=self.lot, **dict(ENTRY, **values))


class DeviceLinesTest(ReportTestCase):

    def test_codes_and_weights(self):
        self.add('laptop')
        self.add('Monitor', manufacturer='Samsung Electronics Co., Ltd.')
        laptop, monitor = report.device_lines(self.lot)

        self.assertEqual(laptop.device_type, self.laptop)
        self.assertEqual(laptop.code('ler_raee'), '20013662')
        self.assertEqual(laptop.weight_kg, Decimal('2.2'))
        self.assertEqual(laptop.weight_source, report.WeightSource.TYPE_DEFAULT)
        # HP is not in the e-RAEE brand catalog: free text.
        self.assertEqual((laptop.brand_code, laptop.brand_name), ('', 'HP'))

        self.assertEqual(monitor.device_type, self.monitor)
        self.assertEqual((monitor.brand_code, monitor.brand_name), ('80', 'SAMSUNG'))

    def test_device_weight_wins(self):
        root, = self.add()
        UserProperty.objects.create(
            owner=self.institution, device_id=root, key=report.WEIGHT_PROPERTY, value='1,8')
        line, = report.device_lines(self.lot)
        self.assertEqual(line.weight_kg, Decimal('1.8'))
        self.assertEqual(line.weight_source, report.WeightSource.DEVICE)

    def test_measured_weight_scales(self):
        self.add(n=2)                  # 2 x 2.2 = 4.4 kg
        self.add('Monitor')            # 4 kg; estimate 8.4 kg
        movement = self.movement(measured_weight_kg=Decimal('16.8'))
        lines = report.device_lines(self.lot, movement)
        self.assertEqual([l.weight_kg for l in lines],
                         [Decimal('4.4'), Decimal('4.4'), Decimal('8')])
        self.assertTrue(all(l.weight_source == report.WeightSource.SCALED for l in lines))
        self.assertEqual(lines[0].estimated_weight_kg, Decimal('2.2'))

    def test_device_without_product_cache(self):
        self.lot.devicelot_set.create(device_id='ereuse24:ffffff')
        line, = report.device_lines(self.lot)
        self.assertEqual(line.shortid, 'FFFFFF')
        self.assertIsNone(line.device_type)
        self.assertIsNone(line.weight_kg)


class BrandTest(TestCase):

    def test_normalize(self):
        self.assertEqual(report.normalize_brand('Hewlett-Packard Co.'), 'HP')
        self.assertEqual(report.normalize_brand('Dell Inc.'), 'DELL')
        self.assertEqual(report.normalize_brand('  lenovo '), 'LENOVO')
        self.assertEqual(report.normalize_brand('LG Electronics'), 'LG')

    def test_resolve(self):
        self.assertEqual(report.resolve_brand('Toshiba Corporation'), ('102', 'TOSHIBA'))
        self.assertEqual(report.resolve_brand('Lenovo Group Ltd.'), ('', 'LENOVO GROUP'))
        self.assertEqual(report.resolve_brand(''), ('', ''))


class GroupedLinesTest(ReportTestCase):

    def test_entry_groups_by_codes(self):
        self.add(n=2)
        self.add(manufacturer='Lenovo')
        self.add('monitor', manufacturer='Samsung')
        self.add('monitor', manufacturer='Samsung', serial='')
        # Ordered by LER-RAEE code: monitors (20013522) before laptops (20013662).
        monitors, laptops = report.grouped_lines(self.lot, self.movement())

        self.assertEqual(codes(laptops), {'ler_raee': '20013662', 'eraee_device_type': '103', 'use': 'D'})
        self.assertEqual(laptops.units, 3)
        self.assertEqual(laptops.weight_kg, Decimal('6.6'))
        self.assertEqual(laptops.other_brands, [('HP', 2), ('LENOVO', 1)])
        self.assertEqual(laptops.quantities, [(Decimal('2.2'), 3, Decimal('6.6'))])
        self.assertEqual(laptops.serials, ['SN1', 'SN2', 'SN3'])

        self.assertEqual(monitors.brands, [('80', 'SAMSUNG', 2)])
        self.assertEqual(monitors.serials, ['SN4'])

    def test_exit_to_shop_groups_by_reused_product(self):
        self.add(n=2)
        line, = report.grouped_lines(self.lot, self.movement(direction='out', destination_type='shop'))
        self.assertEqual(codes(line), {'reuse_product': '02106', 'use': 'D'})

    def test_exit_to_manager_groups_by_treatment_group(self):
        self.add()
        self.add('monitor')
        lines = report.grouped_lines(self.lot, self.movement(direction='out', destination_type='manager'))
        self.assertEqual([codes(l) for l in lines], [
            {'ler_raee': '20013522', 'treatment_group': '16'},
            {'ler_raee': '20013662', 'treatment_group': '16'},
        ])

    def test_lines_of_at_most_1000_units(self):
        lines = [report.DeviceLine(root=str(i), shortid=str(i), mapping=self.laptop.waste_mapping,
                                   weight_kg=Decimal('2.2'))
                 for i in range(2500)]
        grouped = report.grouped_lines(self.lot, lines=lines)
        self.assertEqual([g.units for g in grouped], [1000, 1000, 500])

    def test_devices_without_codes_are_left_out(self):
        self.add()
        self.add('printer')
        line, = report.grouped_lines(self.lot)
        self.assertEqual(line.units, 1)


class ValidateTest(ReportTestCase):

    def test_valid_entry(self):
        self.add('laptop', n=2)
        issues = report.validate(self.lot, self.movement())
        self.assertEqual(messages(issues, 'error'), [])
        # HP is declared as free text.
        self.assertEqual(len(messages(issues, 'warning')), 1)

    def test_no_movement(self):
        self.add()
        self.assertIn("The e-RAEE details of the movement are missing.", messages(report.validate(self.lot)))

    def test_registration_disabled(self):
        self.add()
        registration = self.institution.waste_registration
        registration.enabled = False
        registration.save()
        issues = report.validate(self.lot, self.movement())
        self.assertIn("The organization has not enabled its e-RAEE registration.", messages(issues))

    def test_registration_incomplete(self):
        self.add()
        self.institution.registered_id = ''
        self.institution.save()
        issues = report.validate(self.lot, self.movement())
        self.assertTrue(any('incomplete' in m for m in messages(issues, 'error')))

    def test_products_are_not_declared(self):
        self.add()
        issues = report.validate(self.lot, self.movement(is_waste=False))
        self.assertEqual(len(issues), 1)
        self.assertIn("not declared", issues[0].message)

    def test_entry_needs_who_hands_it_over(self):
        self.add()
        issues = report.validate(self.lot, self.movement(
            depositor_type='', counterparty_nif='', delivery_notes=''))
        self.assertEqual(len(messages(issues, 'error')), 3)

    def test_private_person_to_treatment_manager_1000000043(self):
        self.add()
        issues = report.validate(self.lot, self.movement(depositor_type='01', operation='R1201'))
        self.assertEqual([i.code for i in issues if i.is_error], ['1000000043'])
        issues = report.validate(self.lot, LotWasteMovement(
            lot=self.lot, **dict(ENTRY, depositor_type='01')))
        self.assertEqual([i.code for i in issues if i.is_error], [])

    def test_reused_product_exit_2000000016_17(self):
        self.add()
        issues = report.validate(self.lot, self.movement(
            direction='out', destination_type='shop', operation='R1201'))
        self.assertEqual(sorted(i.code for i in issues if i.is_error), ['2000000016', '2000000017'])

    def test_exit_to_manager(self):
        self.add()
        issues = report.validate(self.lot, self.movement(direction='out', destination_type='manager'))
        self.assertEqual(len(messages(issues, 'error')), 2)  # NIMA and registration, operation

    def test_transporter_4000000004(self):
        self.add()
        issues = report.validate(self.lot, self.movement(transporter_nif='B11111111'))
        self.assertEqual([i.code for i in issues if i.is_error], ['4000000004'])

    def test_device_problems(self):
        self.lot.devicelot_set.create(device_id='ereuse24:ffffff')  # no product type
        self.add('printer')                                          # unknown type
        server = DeviceType.objects.create(institution=self.institution, name='Server')
        self.add('server')                                           # no codes, no weight
        issues = messages(report.validate(self.lot, self.movement()), 'error')
        self.assertEqual(len(issues), 4)
        self.assertIn("1 device has no product type: FFFFFF.", issues)
        self.assertIn("Product types that the organization does not have: printer.", issues)
        self.assertTrue(any(server.display_name in m and 'codes' in m for m in issues))

    def test_empty_lot(self):
        self.assertIn("The lot has no devices.", messages(report.validate(self.lot, self.movement())))

    def test_measured_weight_far_from_estimate(self):
        self.add(n=10)  # 22 kg
        issues = report.validate(self.lot, self.movement(measured_weight_kg=Decimal('30')))
        self.assertTrue(any('30 kg' in m and '22 kg' in m for m in messages(issues, 'warning')))
        issues = report.validate(self.lot, LotWasteMovement(
            lot=self.lot, **dict(ENTRY, measured_weight_kg=Decimal('23'))))
        self.assertFalse(any('measured' in m for m in messages(issues)))

    def test_donor_estimate(self):
        self.add(n=3)
        DonorWasteDeclaration.objects.create(donor=self.donor, **dict(WASTE_ANSWERS, estimated_units=40))
        issues = report.validate(self.lot, self.movement())
        self.assertIn("The donor said about 40 devices and the lot has 3.", messages(issues, 'warning'))

    def test_donor_differences(self):
        self.add(n=1)
        message = ("The donor reported differences with what it offered, and has not "
                   "accepted the devices yet: see the Donor tab.")
        self.donor.differences = timezone.now()
        self.donor.save()
        movement = self.movement()
        self.assertIn(message, messages(report.validate(self.lot, movement), 'warning'))
        # Clarified and accepted, it is only a record.
        self.donor.reconciliation = timezone.now()
        self.donor.save()
        self.assertNotIn(message, messages(report.validate(self.lot, movement)))

    def test_devices_without_serial(self):
        self.add(serial='', n=2)
        issues = report.validate(self.lot, self.movement())
        self.assertIn("2 devices have no serial number.", messages(issues, 'warning'))


class MovementTest(ReportTestCase):

    def test_from_donor(self):
        DonorWasteDeclaration.objects.create(donor=self.donor, **dict(WASTE_ANSWERS, estimated_units=40))
        movement = LotWasteMovement.from_donor(self.lot)
        self.assertTrue(movement.is_entry and movement.is_waste)
        self.assertEqual(movement.counterparty_nif, 'b00000000')
        self.assertEqual(movement.depositor_type, '05')
        self.assertEqual(movement.counterparty_province_code, '08')

    def test_from_donor_without_answers(self):
        movement = LotWasteMovement.from_donor(self.lot)
        self.assertTrue(movement.is_waste)
        self.assertEqual(movement.counterparty_nif, '')

    def test_effective_operation(self):
        registration = self.institution.waste_registration
        self.assertEqual(LotWasteMovement(lot=self.lot).effective_operation(registration), 'R1401')
        self.assertEqual(LotWasteMovement(lot=self.lot, operation='R1201')
                         .effective_operation(registration), 'R1201')
        self.assertEqual(LotWasteMovement(lot=self.lot, direction='out')
                         .effective_operation(registration), '')

    def test_clean(self):
        movement = LotWasteMovement(lot=self.lot, **dict(
            ENTRY, counterparty_nif=' b0 ', depositor_type='99',
            counterparty_municipality_code='280796'))
        with self.assertRaises(Exception) as cm:
            movement.full_clean()
        self.assertEqual(set(cm.exception.message_dict),
                         {'depositor_type', 'counterparty_municipality_code'})
        self.assertEqual(movement.counterparty_nif, 'B0')


class RepeatedSerialTest(ReportTestCase):

    def test_repeated_serial_numbers(self):
        self.add(serial='SAME', n=2)
        issues = report.validate(self.lot, self.movement())
        self.assertTrue(any('SAME' in m for m in messages(issues, 'warning')))

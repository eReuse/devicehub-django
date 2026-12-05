"""Demo data for e-RAEE, on top of ``load_demo_data``: the whole story of a
refurbisher, from the donor's offer to the exit to a shop.

- The organization registered as a WEEE manager, and its product types
  with their e-RAEE codes.
- Donation offers in every status: just invited, sent by the donor and
  pending, accepted and rejected.
- The accepted offer as an incoming lot: donor answers, devices and the
  movement saved, ready to download the e-RAEE sheet.
- An incoming lot whose donor has not confirmed the devices yet.
- The exit of some of the donated laptops, refurbished, to a second-hand
  shop.

The devices are added as the spreadsheet import does (``WebSnapshot``):
they keep their product type, which e-RAEE needs.
"""

import datetime
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from device.models import DeviceType
from eraee.models import (
    DeviceTypeWasteMapping,
    DonorWasteDeclaration,
    InstitutionWasteRegistration,
    LotWasteMovement,
)
from lot.models import DonationOffer, Donor, Lot, LotTag
from user.models import Institution, User
from utils.device import create_doc, create_index, create_property

REGISTRATION = {
    'nima': '0800000001',
    'registration_number': '09G04000000000001',
    'registration_type': 'G04',
    'center_type': '04',
    'ccaa_code': '09',
    'province_code': '08',
    'municipality_code': '080193',  # Barcelona
    'default_entry_operation': 'R1401',
}

# product type -> e-RAEE codes and default weight
TYPE_CODES = {
    'Laptop': {
        'use': 'D', 'ler_raee': '20013662', 'eraee_device_type': '103',
        'reuse_product': '02106', 'treatment_group': '16',
        'default_unit_weight_kg': Decimal('2.2'),
    },
    'Desktop': {
        'use': 'D', 'ler_raee': '20013662', 'eraee_device_type': '15',
        'reuse_product': '06001', 'treatment_group': '16',
        'default_unit_weight_kg': Decimal('8'),
    },
    'Server': {
        'use': 'P', 'ler_raee': '16021462', 'eraee_device_type': '99',
        'reuse_product': '04071', 'treatment_group': '16',
        'default_unit_weight_kg': Decimal('15'),
    },
}

DECLARANT = "circuit-manager@example.org"
ENTRY_TAG = "Entrada"
EXIT_TAG = "Salida"
UNCONFIRMED_LOT = "donante-orgB"
UNCONFIRMED_DONOR = "donor@example.org"
# The donor of that lot checked the devices received and reports a
# difference with what it offered, to clarify by email.
DIFFERENCES = "Ofrecimos 4 portátiles ThinkPad T470 y en la lista hay 3."
ACCEPTED_COMMENT = "Todo correcto. Los cargadores van aparte, en una caja."

INVITED = "nueva-empresa@example.org"

PENDING = {
    'email': "gestoria@example.org",
    'name': "Gestoría Ejemplo SL",
    'contact_name': "Marta Puig",
    'phone': "930 000 000",
    'description': "12 portátiles y 3 ordenadores de sobremesa de la oficina, de unos 6 años. "
                   "Con cargadores, sin pantallas.",
    'units': 15,
    'address': "Carrer de l'Exemple 1, 08001 Barcelona",
    'notes': "Mejor por la mañana.",
}
PENDING_ANSWERS = {
    'handover': 'waste', 'data_erasure': 'receiver',
    'nif': 'B00000001', 'name': "Gestoría Ejemplo SL", 'depositor_type': '05',
    'province_code': '08', 'estimated_units': 15, 'estimated_weight_kg': Decimal('50'),
}

ACCEPTED = {
    'email': "empresa@example.org",
    'name': "Empresa Ejemplo SL",
    'contact_name': "Jordi Serra",
    'phone': "930 000 001",
    'description': "Renovación de equipos: 10 portátiles Dell y 3 sobremesas HP.",
    'address': "Avinguda de l'Exemple 100, 08019 Barcelona",
}
ACCEPTED_LOT = "Donación Empresa Ejemplo"
# (type, manufacturer, model, how many)
ACCEPTED_DEVICES = [
    ("Laptop", "Dell Inc.", "Latitude 5490", 10),
    ("Desktop", "HP", "EliteDesk 800 G3", 3),
]
ACCEPTED_ANSWERS = {
    'handover': 'waste', 'data_erasure': 'certified',
    'nif': 'B00000002', 'name': "Empresa Ejemplo SL", 'depositor_type': '05',
    'province_code': '08', 'estimated_weight_kg': Decimal('45'),
}

REJECTED = {
    'email': "particular@example.org",
    'name': "Particular",
    'description': "Una impresora láser que no funciona.",
    'units': 1,
}

UNCONFIRMED_DEVICES = [
    ("Laptop", "Lenovo", "ThinkPad T470", 3),
]

EXIT_LOT = "Venta Botiga Exemple"
EXIT_UNITS = 6  # of the donated laptops
SHOP = {
    'destination_type': 'shop',
    'operation': 'R1401',
    'counterparty_nif': 'B00000003',
    'counterparty_name': "Botiga de Segona Mà Exemple SL",
    'counterparty_province_code': '08',
    'counterparty_municipality_code': '080193',
    'counterparty_address': "Carrer de la Botiga 5, 08002 Barcelona",
    'delivery_notes': "ALB-DEMO-0002",
}


class Command(BaseCommand):
    help = "Create e-RAEE demo data: donation offers and lots from the offer to the exit"

    def handle(self, *args, **kwargs):
        self.institution = Institution.objects.first()
        if not self.institution:
            raise CommandError("No institution found.")
        self.admin = User.objects.filter(institution=self.institution, is_admin=True).first()
        if not self.admin:
            raise CommandError(f"No admin found in institution '{self.institution}'.")
        self.serial = 0

        self.create_registration()
        self.create_mappings()
        self.create_offers()
        self.create_unconfirmed_lot()
        self.stdout.write(self.style.SUCCESS(
            f"Created e-RAEE demo data for institution '{self.institution.name}'."))

    def create_registration(self):
        # e-RAEE needs a Spanish organization with a tax ID.
        self.institution.country = 'ES'
        self.institution.registered_id = self.institution.registered_id or 'G00000000'
        self.institution.save()

        registration, _created = InstitutionWasteRegistration.objects.update_or_create(
            institution=self.institution,
            defaults=dict(REGISTRATION, enabled=True),
        )
        registration.full_clean()
        declarant = User.objects.filter(institution=self.institution, email=DECLARANT).first()
        if declarant:
            registration.declarants.add(declarant)

    def create_mappings(self):
        for name, codes in TYPE_CODES.items():
            device_type = DeviceType.objects.filter(
                institution=self.institution, name__iexact=name).first()
            if device_type:
                DeviceTypeWasteMapping.objects.update_or_create(
                    device_type=device_type, defaults=codes)

    def create_offers(self):
        self.offer(INVITED)

        pending = self.offer(**PENDING)
        pending.available_from = timezone.localdate() + datetime.timedelta(days=7)
        pending.submit()
        self.answers(offer=pending, **PENDING_ANSWERS)

        units = sum(n for *_rest, n in ACCEPTED_DEVICES)
        accepted = self.offer(**ACCEPTED, units=units)
        if not accepted.lot:
            accepted.submit()
            self.answers(offer=accepted, estimated_units=units, **ACCEPTED_ANSWERS)
            self.create_accepted_lot(accepted)

        rejected = self.offer(**REJECTED)
        rejected.submit()
        rejected.reject()

    def create_accepted_lot(self, offer):
        lot = offer.accept(ACCEPTED_LOT, self.tag(ENTRY_TAG), self.admin)
        devices = self.add_devices(lot, ACCEPTED_DEVICES)
        # The donor confirmed the devices that arrived.
        Donor.objects.filter(lot=lot).update(reconciliation=timezone.now(), comment=ACCEPTED_COMMENT)
        movement = LotWasteMovement.from_donor(lot)
        movement.date = timezone.localdate()
        movement.delivery_notes = "ALB-DEMO-0001"
        movement.save()

        # Some of the laptops, refurbished, go to a shop.
        exit_lot = Lot.objects.create(
            name=EXIT_LOT, owner=self.institution, user=self.admin, type=self.tag(EXIT_TAG))
        for device_id in devices[:EXIT_UNITS]:
            exit_lot.add(device_id)
        LotWasteMovement.objects.create(
            lot=exit_lot, direction='out', date=timezone.localdate(), **SHOP)

    def create_unconfirmed_lot(self):
        lot = Lot.objects.filter(owner=self.institution, name=UNCONFIRMED_LOT).first()
        if not lot or Donor.objects.filter(lot=lot).exists():
            return
        self.add_devices(lot, UNCONFIRMED_DEVICES)
        Donor.objects.get_or_create(
            lot=lot, email=UNCONFIRMED_DONOR,
            defaults={'comment': DIFFERENCES, 'differences': timezone.now()})

    def offer(self, email, **values):
        offer, _created = DonationOffer.objects.update_or_create(
            owner=self.institution, email=email,
            defaults=dict(values, user=self.admin),
        )
        return offer

    def answers(self, offer, **values):
        DonorWasteDeclaration.objects.update_or_create(
            offer=offer, defaults=dict(values, answered_at=timezone.now()))

    def tag(self, name):
        tags = LotTag.objects.filter(owner=self.institution, inbox=False).order_by('order')
        return tags.filter(name=name).first() or tags.first()

    def add_devices(self, lot, devices):
        """Add the devices to the lot as the spreadsheet import would, and
        return their ids."""
        ids = []
        for dev_type, manufacturer, model, count in devices:
            for _i in range(count):
                self.serial += 1
                doc = create_doc({
                    'type': dev_type,
                    'manufacturer': manufacturer,
                    'model': model,
                    'serial': f"ERAEE{self.serial:06d}",
                })
                create_index(doc, self.admin)
                create_property(doc, self.admin, commit=True)
                lot.add(doc['WEB_ID'])
                ids.append(doc['WEB_ID'])
        return ids

"""What a lot means for e-RAEE: its devices with their codes and weights,
grouped as e-RAEE wants them, and what is wrong or missing before declaring.

Plain functions with no views, shared by the export of the lot and, later,
by the web service client. They read the devices like the device export
does (``device/services/exporter.py``): one ``ProductCache`` row per
canonical device of the lot.
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from device.models import DeviceType
from device.product_cache import ProductCache
from eraee.models import (
    REUSE_OPERATIONS,
    DeviceTypeWasteMapping,
    DonorWasteDeclaration,
    InstitutionWasteRegistration,
    LotWasteMovement,
    WasteCatalogEntry,
)
from evidence.models import UserProperty
from lot.models import Donor

# User property with the weight of one device, when it is known. It wins over
# the default weight of its product type.
WEIGHT_PROPERTY = 'eraee:weight_kg'

# e-RAEE accepts at most this many units in one line.
MAX_UNITS_PER_LINE = 1000

# A measured weight this far from the estimate raises an alarm in e-RAEE.
WEIGHT_TOLERANCE = Decimal('0.10')

KG = Decimal('0.001')


class WeightSource:
    DEVICE = 'device'
    TYPE_DEFAULT = 'type_default'
    SCALED = 'scaled'
    NONE = ''


@dataclass
class DeviceLine:
    """One device of the lot, with what e-RAEE needs to know about it."""
    root: str
    shortid: str
    type: str = ''
    manufacturer: str = ''
    model: str = ''
    serial: str = ''
    device_type: DeviceType = None
    mapping: DeviceTypeWasteMapping = None
    weight_kg: Decimal = None
    weight_source: str = WeightSource.NONE
    # The weight before scaling to a measured weight.
    estimated_weight_kg: Decimal = None
    brand_code: str = ''
    brand_name: str = ''

    def code(self, name):
        """A code of the e-RAEE mapping of its type, or ''."""
        return getattr(self.mapping, name, '') if self.mapping else ''


@dataclass
class GroupedLine:
    """One line to declare: devices that share their e-RAEE codes, with
    units per brand and per unit weight, as e-RAEE asks for them."""
    ler_raee: str = ''
    eraee_device_type: str = ''
    use: str = ''
    reuse_product: str = ''
    treatment_group: str = ''
    units: int = 0
    weight_kg: Decimal = Decimal('0')
    brands: list = field(default_factory=list)        # [(code, label, units)]
    other_brands: list = field(default_factory=list)  # [(name, units)]
    quantities: list = field(default_factory=list)    # [(unit weight, units, weight)]
    serials: list = field(default_factory=list)
    devices: list = field(default_factory=list)       # DeviceLine


@dataclass
class Issue:
    """Something to fix (``error``) or to look at (``warning``) before
    declaring. ``code`` is the e-RAEE error code it avoids, when there is one."""
    level: str
    message: str
    code: str = ''

    ERROR = 'error'
    WARNING = 'warning'

    @property
    def is_error(self):
        return self.level == self.ERROR


# --- Brands ---------------------------------------------------------------

_SUFFIXES = re.compile(
    r'\b(INC|INCORPORATED|LTD|LIMITED|LLC|CORP|CORPORATION|CO|COMPANY|SA|SL|SAU|'
    r'SLU|GMBH|AG|BV|NV|PLC|SPA|SRL|KK|ELECTRONICS|COMPUTER|COMPUTERS)\b')

# Manufacturer names that snapshots bring and that are the same brand.
_ALIASES = {
    'HEWLETT PACKARD': 'HP',
    'HEWLETTPACKARD': 'HP',
    'HP ENTERPRISE': 'HP',
    'LG ELECTRONICS': 'LG',
    'FUJITSU SIEMENS': 'FUJITSU',
    'SAMSUNG ELECTRONICS': 'SAMSUNG',
}


def normalize_brand(name):
    """``"Hewlett-Packard Co."`` → ``"HP"``: upper case, no punctuation, no
    company suffixes, and known aliases."""
    text = re.sub(r'[^A-Z0-9 ]+', ' ', (name or '').upper().replace('-', ' '))
    text = ' '.join(text.split())
    if text in _ALIASES:
        return _ALIASES[text]
    text = ' '.join(_SUFFIXES.sub(' ', text).split())
    return _ALIASES.get(text, text)


class BrandResolver:
    """Looks manufacturers up in the e-RAEE brand catalog. Brands that are not
    there are declared as free text (``otherBrand`` in e-RAEE)."""

    def __init__(self):
        self.catalog = {}
        for entry in WasteCatalogEntry.entries(WasteCatalogEntry.Catalog.BRAND):
            self.catalog.setdefault(normalize_brand(entry.label), entry)

    def resolve(self, manufacturer):
        """``(code, name)``: the catalog code and label or, for a brand that
        is not in the catalog, ``('', normalized name)``, so that "Dell" and
        "Dell Inc." count as one brand."""
        name = normalize_brand(manufacturer)
        entry = self.catalog.get(name)
        if entry:
            return entry.code, entry.label
        return '', name


def resolve_brand(manufacturer):
    return BrandResolver().resolve(manufacturer)


# --- Devices --------------------------------------------------------------

def _parse_weight(value):
    try:
        weight = Decimal(str(value).strip().replace(',', '.'))
    except (InvalidOperation, ValueError):
        return None
    return weight if weight >= 0 else None


def lot_roots(lot):
    """The canonical ids of the devices of the lot."""
    return list(
        lot.devicelot_set.order_by('device_id').values_list('device_id', flat=True).distinct())


def device_lines(lot, movement=None):
    """One ``DeviceLine`` per device of the lot.

    The weight of a device is its ``eraee:weight_kg`` property or, failing
    that, the default weight of its product type. If the movement has a
    measured weight, the weights are scaled so that they add up to it.
    """
    owner = lot.owner
    roots = lot_roots(lot)
    cache = {p.root: p for p in ProductCache.objects.filter(owner=owner, root__in=roots)}
    types = {t.name.lower(): t for t in DeviceType.objects.filter(institution=owner)}
    mappings = {
        m.device_type_id: m
        for m in DeviceTypeWasteMapping.objects.filter(device_type__institution=owner)
    }
    weights = {}
    for device_id, value in UserProperty.objects.filter(
            owner=owner, device_id__in=roots, key=WEIGHT_PROPERTY,
            type=UserProperty.Type.USER).values_list('device_id', 'value'):
        weights[device_id] = _parse_weight(value)
    brands = BrandResolver()

    lines = []
    for root in roots:
        product = cache.get(root)
        line = DeviceLine(root=root, shortid=root.split(':')[-1][:6].upper())
        if product:
            line.shortid = product.shortid or line.shortid
            line.type = product.type
            line.manufacturer = product.manufacturer
            line.model = product.model
            line.serial = product.serial
        line.device_type = types.get(line.type.lower()) if line.type else None
        if line.device_type:
            line.mapping = mappings.get(line.device_type.pk)
        if weights.get(root) is not None:
            line.weight_kg, line.weight_source = weights[root], WeightSource.DEVICE
        elif line.mapping and line.mapping.default_unit_weight_kg is not None:
            line.weight_kg = line.mapping.default_unit_weight_kg
            line.weight_source = WeightSource.TYPE_DEFAULT
        line.estimated_weight_kg = line.weight_kg
        line.brand_code, line.brand_name = brands.resolve(line.manufacturer)
        lines.append(line)

    measured = movement.measured_weight_kg if movement else None
    estimated = sum((l.weight_kg for l in lines if l.weight_kg is not None), Decimal('0'))
    if measured and estimated:
        factor = measured / estimated
        for line in lines:
            if line.weight_kg is not None:
                line.weight_kg = (line.weight_kg * factor).quantize(KG)
                line.weight_source = WeightSource.SCALED
    return lines


# --- Grouping -------------------------------------------------------------

def _group_key(line, movement):
    """The codes that make a line in e-RAEE, or None if the device lacks them."""
    direction = movement.direction if movement else LotWasteMovement.Direction.IN
    if direction == LotWasteMovement.Direction.IN:
        if not line.code('ler_raee'):
            return None
        return {'ler_raee': line.code('ler_raee'),
                'eraee_device_type': line.code('eraee_device_type'),
                'use': line.code('use')}
    if movement.destination_type == LotWasteMovement.Destination.SHOP:
        if not line.code('reuse_product'):
            return None
        return {'reuse_product': line.code('reuse_product'), 'use': line.code('use')}
    if not line.code('treatment_group'):
        return None
    return {'ler_raee': line.code('ler_raee'),
            'treatment_group': line.code('treatment_group')}


def _summarize(key, devices):
    group = GroupedLine(**key, devices=devices, units=len(devices))
    brands, other_brands, quantities = Counter(), Counter(), defaultdict(int)
    labels = {}
    for line in devices:
        if line.brand_code:
            brands[line.brand_code] += 1
            labels[line.brand_code] = line.brand_name
        elif line.brand_name:
            other_brands[line.brand_name] += 1
        if line.weight_kg is not None:
            quantities[line.weight_kg] += 1
            group.weight_kg += line.weight_kg
        if line.serial:
            group.serials.append(line.serial)
    group.brands = [(code, labels[code], units) for code, units in sorted(brands.items())]
    group.other_brands = sorted(other_brands.items())
    group.quantities = [(w, units, w * units) for w, units in sorted(quantities.items())]
    return group


def grouped_lines(lot, movement=None, lines=None):
    """The lines to declare, as e-RAEE groups them.

    Entries: by LER-RAEE code, appliance type and use. Exits prepared for
    reuse (to a shop or final user): by reused product. Other exits: by
    LER-RAEE code and treatment group. A line has at most 1000 units; devices
    without the codes are left out (``validate`` reports them).
    """
    lines = device_lines(lot, movement) if lines is None else lines
    groups = {}
    for line in lines:
        key = _group_key(line, movement)
        if key is not None:
            groups.setdefault(tuple(sorted(key.items())), []).append(line)

    def order(key):
        codes = dict(key)
        return tuple(codes.get(name, '') for name in (
            'ler_raee', 'eraee_device_type', 'use', 'reuse_product', 'treatment_group'))

    result = []
    for key in sorted(groups, key=order):
        devices = groups[key]
        for start in range(0, len(devices), MAX_UNITS_PER_LINE):
            result.append(_summarize(dict(key), devices[start:start + MAX_UNITS_PER_LINE]))
    return result


# --- Validation -----------------------------------------------------------

def format_kg(value):
    """``Decimal('90.500')`` → ``'90.5'``, ``Decimal('100')`` → ``'100'``."""
    return format(value.quantize(KG).normalize(), 'f')


def _names(values, limit=5):
    values = sorted(values)
    text = ', '.join(values[:limit])
    return text + (', …' if len(values) > limit else '')


def _registration_issues(institution):
    registration = InstitutionWasteRegistration.objects.filter(institution=institution).first()
    if not registration or not registration.enabled:
        return None, [Issue(Issue.ERROR, _("The organization has not enabled its e-RAEE registration."))]
    missing = registration.missing()
    if missing:
        return registration, [Issue(Issue.ERROR, _("The e-RAEE registration is incomplete: %(missing)s.")
                                    % {'missing': ', '.join(str(m) for m in missing)})]
    return registration, []


def _movement_issues(movement, registration):
    issues = []

    def error(message, code=''):
        issues.append(Issue(Issue.ERROR, message, code))

    if movement.is_entry:
        if not movement.is_waste:
            error(_("The lot comes in as products, not as waste: it is not declared to e-RAEE."))
            return issues
        if not movement.depositor_type:
            error(_("Who hands over the waste: the depositor type is missing."))
        if not movement.counterparty_name or not movement.counterparty_nif:
            error(_("Who hands over the waste: the tax ID (NIF) or the legal name is missing."))
        if movement.depositor_type in ('02', '03', '09') and not movement.counterparty_province_code:
            error(_("This depositor type needs the province."))
        operation = movement.effective_operation(registration)
        if movement.depositor_type == '01' and registration and \
                registration.center_type == '04' and operation not in REUSE_OPERATIONS:
            error(_("A treatment manager can only take waste from a private person "
                    "to prepare it for reuse (R1401)."), '1000000043')
    else:
        if not movement.destination_type:
            error(_("The destination of the exit is missing."))
        if not movement.counterparty_name or not movement.counterparty_nif:
            error(_("Destination: the tax ID (NIF) or the legal name is missing."))
        if movement.destination_type == LotWasteMovement.Destination.SHOP:
            if movement.effective_operation(registration) not in REUSE_OPERATIONS:
                error(_("A reused product can only leave from a preparation for reuse "
                        "operation (R1401)."), '2000000017')
            if not movement.counterparty_address or not movement.counterparty_province_code:
                error(_("Destination: a shop needs its address and province."), '2000000016')
        elif movement.destination_type == LotWasteMovement.Destination.MANAGER:
            if not movement.counterparty_nima or not movement.counterparty_registration_number:
                error(_("Destination: a waste manager needs its NIMA and registration number."))
            if not movement.destination_operation:
                error(_("The operation at the destination is missing."))

    has_transporter = any(getattr(movement, f) for f in (
        'transporter_nif', 'transporter_name', 'transporter_nima',
        'transporter_registration_number'))
    if has_transporter and registration and registration.center_type == '04' and not (
            movement.transporter_nif and movement.transporter_nima
            and movement.transporter_registration_number):
        error(_("Transporter: a treatment manager has to give its tax ID (NIF), NIMA "
                "and registration number."), '4000000004')

    if not movement.di_identifier and not movement.delivery_notes:
        error(_("Give the identification document (DI) or the delivery notes."))
    return issues


def _device_issues(lines, movement):
    issues = []

    def error(message, code=''):
        issues.append(Issue(Issue.ERROR, message, code))

    def warning(message):
        issues.append(Issue(Issue.WARNING, message))

    if not lines:
        error(_("The lot has no devices."))
        return issues

    no_type = [l.shortid for l in lines if not l.type]
    if no_type:
        error(ngettext("%(count)d device has no product type: %(ids)s.",
                       "%(count)d devices have no product type: %(ids)s.", len(no_type))
              % {'count': len(no_type), 'ids': _names(no_type)})

    unknown = {l.type for l in lines if l.type and not l.device_type}
    if unknown:
        error(_("Product types that the organization does not have: %(types)s.")
              % {'types': _names(unknown)})

    without_codes = {l.device_type.display_name for l in lines
                     if l.device_type and _group_key(l, movement) is None}
    if without_codes:
        error(_("Product types without the e-RAEE codes this movement needs: %(types)s.")
              % {'types': _names(without_codes)})

    # e-RAEE rejects an appliance type without a use and the other way round.
    incoherent = {l.device_type.display_name for l in lines if l.mapping
                  and bool(l.mapping.eraee_device_type) != bool(l.mapping.use)}
    if incoherent:
        error(_("Appliance type and use go together: fill in both or neither for %(types)s.")
              % {'types': _names(incoherent)}, '1000000041/42')

    no_weight = {l.device_type.display_name for l in lines
                 if l.device_type and l.weight_kg is None}
    if no_weight:
        error(_("No weight for %(types)s: give a default weight per unit to the product type.")
              % {'types': _names(no_weight)})

    free_brands = {l.brand_name for l in lines if l.brand_name and not l.brand_code}
    if free_brands:
        warning(_("Brands that are not in the e-RAEE catalog, declared as free text: %(brands)s.")
                % {'brands': _names(free_brands)})

    serials = Counter(l.serial for l in lines if l.serial)
    repeated = [serial for serial, count in serials.items() if count > 1]
    if repeated:
        warning(_("Serial numbers that appear more than once: %(serials)s. Check that "
                  "they are not the same device.") % {'serials': _names(repeated)})

    no_serial = [l.shortid for l in lines if not l.serial]
    if no_serial:
        warning(ngettext("%(count)d device has no serial number.",
                         "%(count)d devices have no serial number.", len(no_serial))
                % {'count': len(no_serial)})
    return issues


def _weight_issues(lot, lines, movement):
    """The measured weight against the estimate, and the devices against the
    donor's estimate."""
    issues = []
    if movement and movement.measured_weight_kg:
        estimated = sum((l.estimated_weight_kg for l in lines
                         if l.estimated_weight_kg is not None), Decimal('0'))
        measured = movement.measured_weight_kg
        if estimated and abs(measured - estimated) > estimated * WEIGHT_TOLERANCE:
            issues.append(Issue(Issue.WARNING, _(
                "The measured weight (%(measured)s kg) is more than 10%% away from the "
                "estimate (%(estimated)s kg); e-RAEE raises an alarm. The weights have "
                "been scaled to the measured one.") % {
                    'measured': format_kg(measured), 'estimated': format_kg(estimated)}))

    declaration = DonorWasteDeclaration.objects.filter(donor__lot=lot).first()
    if declaration and declaration.estimated_units and declaration.estimated_units != len(lines):
        issues.append(Issue(Issue.WARNING, _(
            "The donor said about %(estimated)d devices and the lot has %(count)d.")
            % {'estimated': declaration.estimated_units, 'count': len(lines)}))
    if Donor.objects.filter(lot=lot, differences__isnull=False, reconciliation__isnull=True).exists():
        issues.append(Issue(Issue.WARNING, _(
            "The donor reported differences with what it offered, and has not accepted "
            "the devices yet: see the Donor tab.")))
    return issues


def validate(lot, movement=None, lines=None):
    """What prevents declaring the lot (errors) or deserves a look
    (warnings). ``movement`` defaults to the one saved for the lot."""
    if movement is None:
        movement = LotWasteMovement.objects.filter(lot=lot).first()
    registration, issues = _registration_issues(lot.owner)
    if movement is None:
        issues.append(Issue(Issue.ERROR, _("The e-RAEE details of the movement are missing.")))
        return issues
    issues += _movement_issues(movement, registration)
    if movement.is_entry and not movement.is_waste:
        return issues
    lines = device_lines(lot, movement) if lines is None else lines
    issues += _device_issues(lines, movement)
    issues += _weight_issues(lot, lines, movement)
    return issues

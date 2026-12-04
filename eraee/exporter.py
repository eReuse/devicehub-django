"""The sheet of a lot for e-RAEE, to type it into the e-RAEE web site while
there is no web service. Same formats and libraries as the device export
(``device/services/exporter.py``): xlsx with openpyxl and csv.
"""

import csv
import re
import unicodedata
from io import BytesIO, StringIO

from django.http import HttpResponse
from django.utils import timezone
from django.utils.translation import gettext as _
from openpyxl import Workbook

from eraee.models import WasteCatalogEntry
from eraee.report import format_kg

Catalog = WasteCatalogEntry.Catalog


def _label(catalog, code):
    """``"20013662 · Small IT…"``, or the code if it is not in the catalog."""
    if not code:
        return ''
    entry = WasteCatalogEntry.get(catalog, code)
    return str(entry) if entry else code


def _units(pairs):
    return '; '.join(f"{name}: {units}" for name, units in pairs)


class LotDeclarationExport:
    """The movement, the lines to declare, the devices and the validation of
    a lot, in the order of the forms of the e-RAEE web site."""

    def __init__(self, lot, movement, registration, lines, grouped, issues):
        self.lot = lot
        self.movement = movement
        self.registration = registration
        self.lines = lines
        self.grouped = grouped
        self.issues = issues

    def _get_filename(self):
        # "Donación" → "Donacion": keep the letters, drop the accents.
        name = unicodedata.normalize('NFKD', self.lot.name or str(self.lot.pk))
        name = name.encode('ascii', 'ignore').decode()
        name = re.sub(r'[\s/\\,;:|]+', '_', name.strip())
        name = re.sub(r'[^a-zA-Z0-9\-_]', '', name)
        return f"eraee_{name}_{timezone.now():%Y-%m-%d}"

    # --- Sheets -----------------------------------------------------------

    def movement_rows(self):
        m, r = self.movement, self.registration
        institution = self.lot.owner
        rows = [
            (_("Organization"), institution.name),
            (_("Tax ID (NIF)"), institution.registered_id or ''),
            (_("NIMA"), r.nima),
            (_("Registration number"), r.registration_number),
            (_("Registration type"), _label(Catalog.REGISTRATION_TYPE, r.registration_type)),
            (_("Facility type"), _label(Catalog.CENTER_TYPE, r.center_type)),
            (_("Autonomous community"), _label(Catalog.CCAA, r.ccaa_code)),
            (_("Province"), _label(Catalog.PROVINCE, r.province_code)),
            (_("Municipality"), _label(Catalog.MUNICIPALITY, r.municipality_code)),
            (_("Lot"), self.lot.name),
            (_("Movement"), m.get_direction_display()),
        ]
        if m.is_entry:
            rows += [
                (_("Comes in as waste"), _("Yes") if m.is_waste else _("No")),
                (_("Depositor type"), _label(Catalog.DEPOSITOR_TYPE, m.depositor_type)),
            ]
        else:
            rows += [
                (_("Destination"), m.get_destination_type_display()),
                (_("Operation at the destination"), _label(Catalog.OPERATION, m.destination_operation)),
            ]
        rows += [
            (_("Date"), m.date or ''),
            (_("Operation at the facility"), _label(Catalog.OPERATION, m.effective_operation(r))),
            (_("Tax ID (NIF)"), m.counterparty_nif),
            (_("Legal name"), m.counterparty_name),
            (_("NIMA"), m.counterparty_nima),
            (_("Registration number"), m.counterparty_registration_number),
            (_("Registration type"), _label(Catalog.REGISTRATION_TYPE, m.counterparty_registration_type)),
            (_("Province"), _label(Catalog.PROVINCE, m.counterparty_province_code)),
            (_("Municipality"), _label(Catalog.MUNICIPALITY, m.counterparty_municipality_code)),
            (_("Address"), m.counterparty_address),
            (_("Transporter tax ID (NIF)"), m.transporter_nif),
            (_("Transporter name"), m.transporter_name),
            (_("Transporter NIMA"), m.transporter_nima),
            (_("Transporter registration number"), m.transporter_registration_number),
            (_("Transporter registration type"),
             _label(Catalog.REGISTRATION_TYPE, m.transporter_registration_type)),
            (_("Identification document (DI)"), m.di_identifier),
            (_("Delivery notes"), m.delivery_notes),
            (_("Measured weight (kg)"), m.measured_weight_kg if m.measured_weight_kg is not None else ''),
            (_("e-RAEE reference"), m.eraee_reference),
            (_("Observations"), m.observations),
        ]
        return rows

    def line_headers(self):
        return [
            _("LER-RAEE code"), _("e-RAEE appliance type"), _("Use"), _("Reused product"),
            _("Treatment group"), _("Units"), _("Weight (kg)"), _("Brands (e-RAEE code: units)"),
            _("Other brands (name: units)"), _("Weight per unit (kg: units)"), _("Serial numbers"),
        ]

    def line_rows(self):
        for g in self.grouped:
            yield [
                _label(Catalog.LER_RAEE, g.ler_raee),
                _label(Catalog.DEVICE_TYPE, g.eraee_device_type),
                g.use,
                _label(Catalog.REUSE_PRODUCT, g.reuse_product),
                _label(Catalog.TREATMENT_GROUP, g.treatment_group),
                g.units,
                g.weight_kg,
                _units((f"{code} {label}", units) for code, label, units in g.brands),
                _units(g.other_brands),
                _units((format_kg(weight), units) for weight, units, _total in g.quantities),
                ' '.join(g.serials),
            ]

    def device_headers(self):
        return [
            'ID', _("Product type"), _("Manufacturer"), _("Model"), _("Serial number"),
            _("e-RAEE brand"), _("LER-RAEE code"), _("e-RAEE appliance type"), _("Use"),
            _("Reused product"), _("Treatment group"), _("Weight (kg)"), _("Weight from"),
        ]

    def device_rows(self):
        sources = {
            'device': _("Device"), 'type_default': _("Product type"),
            'scaled': _("Scaled to the measured weight"), '': '',
        }
        for line in self.lines:
            yield [
                line.shortid, line.type, line.manufacturer, line.model, line.serial,
                line.brand_code or line.brand_name,
                line.code('ler_raee'), line.code('eraee_device_type'), line.code('use'),
                line.code('reuse_product'), line.code('treatment_group'),
                line.weight_kg if line.weight_kg is not None else '',
                sources.get(line.weight_source, ''),
            ]

    def issue_rows(self):
        levels = {'error': _("Error"), 'warning': _("Warning")}
        for issue in self.issues:
            yield [levels.get(issue.level, issue.level), issue.code, str(issue.message)]

    # --- Formats ----------------------------------------------------------

    def create_export(self, export_format):
        filename = self._get_filename()

        if export_format == 'csv':
            # The lines only: the other sheets do not fit in one table.
            buffer = StringIO()
            writer = csv.writer(buffer)
            writer.writerow(self.line_headers())
            writer.writerows(self.line_rows())
            return HttpResponse(
                buffer.getvalue(),
                content_type='text/csv; charset=utf-8',
                headers={'Content-Disposition': f'attachment; filename="{filename}.csv"'},
            )

        if export_format == 'xlsx':
            wb = Workbook(write_only=True)
            sheets = (
                (_("Movement"), None, self.movement_rows()),
                (_("e-RAEE lines"), self.line_headers(), self.line_rows()),
                (_("Devices"), self.device_headers(), self.device_rows()),
                (_("Validation"), [_("Level"), _("e-RAEE code"), _("Message")], self.issue_rows()),
            )
            for title, headers, rows in sheets:
                ws = wb.create_sheet(title=title[:31])
                if headers:
                    ws.append(headers)
                for row in rows:
                    ws.append(list(row))

            buffer = BytesIO()
            wb.save(buffer)
            return HttpResponse(
                content=buffer.getvalue(),
                content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                headers={'Content-Disposition': f'attachment; filename="{filename}.xlsx"'},
            )

        raise ValueError(f"Unsupported export format: {export_format}")

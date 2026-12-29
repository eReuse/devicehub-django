import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count

from impact_report.render import read_logo, render_html
from impact_report.services import (
    CATEGORIES, ROLES, build_report, donation_lots, load_factors,
    parse_period, resolve_states,
)
from lot.models import Lot
from user.models import Institution


class Command(BaseCommand):
    help = (
        "Write a static report (index.html and report.json) with the aggregated "
        "activity and impact of an institution."
    )

    def add_arguments(self, parser):
        parser.add_argument("institution", help="Institution name")
        parser.add_argument(
            "--period",
            help="YYYY, YYYY-S1, YYYY-S2 or YYYY-MM. With --lot or --donor it is "
                 "optional, and selects the lots registered in it")
        which = parser.add_mutually_exclusive_group()
        which.add_argument(
            "--lot", action="append", type=int, default=[], metavar="ID",
            help="Report on a donation: the id of its lot; repeat it to join several")
        which.add_argument(
            "--donor", action="append", default=[], metavar="EMAIL",
            help="Report on the donations of a donor: the e-mail in its lots; "
                 "repeat it if there are several")
        which.add_argument(
            "--list-lots", action="store_true",
            help="Only list the lots, with their id and donor")
        parser.add_argument(
            "--donor-name", help="Name to show in the report of a lot or donor")
        parser.add_argument(
            "--state", action="append", default=[], metavar="ROLE=STATE",
            help="Meaning of a state, by name or order number; repeat it as "
                 "needed. The default states need none. "
                 f"Roles: {', '.join(ROLES)}")
        parser.add_argument(
            "--type", action="append", default=[], metavar="CATEGORY=TYPE",
            help="Category of a custom product type; repeat it as needed. "
                 f"Categories: {', '.join(CATEGORIES)}")
        parser.add_argument(
            "--lang", default="en", choices=[code for code, _ in settings.LANGUAGES],
            help="Language shown first; the page always has all of them")
        parser.add_argument(
            "--logo", metavar="FILE",
            help="Logo of the institution (SVG, PNG, JPEG or WebP), shown with "
                 "the one of eReuse.org")
        parser.add_argument("--factors", help="Alternative to factors.json")
        parser.add_argument("--out", default="impact-report", help="Output directory")

    @staticmethod
    def _pairs(values, option):
        pairs = []
        for value in values:
            left, sep, right = value.partition("=")
            if not (left and sep and right):
                raise CommandError(f"{option} expects two parts joined by '=', not '{value}'")
            pairs.append((left.strip().lower(), right.strip()))
        return pairs

    def list_lots(self, institution):
        lots = (
            Lot.objects.filter(owner=institution).select_related("type")
            .prefetch_related("donor_set")
            .annotate(total=Count("devicelot")).order_by("type__order", "created", "pk")
        )
        for lot in lots:
            donors = ", ".join(donor.email for donor in lot.donor_set.all())
            self.stdout.write("\t".join((
                str(lot.pk), f"{lot.created:%Y-%m-%d}", lot.type.name, lot.name or "-",
                f"{lot.total} devices", donors or "-")))

    def handle(self, *args, **options):
        try:
            institution = Institution.objects.get(name=options["institution"])
        except Institution.DoesNotExist:
            raise CommandError(f"Institution '{options['institution']}' not found.")

        if options["list_lots"]:
            return self.list_lots(institution)
        donation = bool(options["lot"] or options["donor"])
        if not (donation or options["period"]):
            raise CommandError("Give a --period, a --lot or a --donor.")
        if options["donor_name"] and not donation:
            raise CommandError("--donor-name needs --lot or --donor.")

        type_map = {}
        for category, name in self._pairs(options["type"], "--type"):
            if category not in CATEGORIES:
                raise CommandError(f"Unknown category '{category}'.")
            type_map[name] = category

        try:
            start, end = parse_period(options["period"]) if options["period"] else (None, None)
            lots = donation_lots(
                institution, options["lot"], options["donor"], start and (start, end),
            ) if donation else None
            states = resolve_states(
                institution, self._pairs(options["state"], "--state"))
            report = build_report(
                institution, start, end, states, type_map,
                load_factors(options["factors"]), lots, options["donor_name"])
            logo = read_logo(options["logo"]) if options["logo"] else None
        except (OSError, ValueError) as err:
            raise CommandError(str(err))

        out = Path(options["out"])
        out.mkdir(parents=True, exist_ok=True)
        (out / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (out / "index.html").write_text(
            render_html(report, options["lang"], logo), encoding="utf-8")
        self.stdout.write(self.style.SUCCESS(f"Report written to {out}/index.html"))
        if report["quality"]["devices_in_unmapped_state"]:
            self.stdout.write(self.style.WARNING(
                f"{report['quality']['devices_in_unmapped_state']} products are in a "
                "state without a role; add --state for it if it matters."))

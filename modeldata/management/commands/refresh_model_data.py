from django.core.management.base import BaseCommand, CommandError

from modeldata import sources
from modeldata.refresh import link_eprel, refresh


class Command(BaseCommand):
    help = (
        "Fill and refresh public data about the device models in the inventory from external sources "
        "(endoflife.date, and EPREL for models linked to a registration number). Only missing, stale or "
        "failed entries are fetched. Passports issued afterwards use it; issued ones are not changed. "
        "Meant to run from cron, e.g. weekly."
    )

    def add_arguments(self, parser):
        parser.add_argument("--owner", type=int, default=None,
                            help="Only the models in this institution's inventory (default: all institutions).")
        parser.add_argument("--max-age", type=int, default=30,
                            help="Days after which an entry is fetched again (default: 30).")
        parser.add_argument("--model", nargs=2, metavar=("MANUFACTURER", "MODEL"),
                            help="Only this model, even if it is not in the inventory.")
        parser.add_argument("--eprel", metavar="NUMBER_OR_URL",
                            help="Link the --model to its EPREL registration number (or the URL of its energy "
                                 "label QR code) and fetch it.")

    def handle(self, *args, **options):
        http = sources.Http()
        log = self.stdout.write

        if options["eprel"]:
            if not options["model"]:
                raise CommandError("--eprel needs --model MANUFACTURER MODEL")
            number = sources.eprel_number(options["eprel"])
            if not number:
                raise CommandError(f"Not an EPREL registration number or URL: {options['eprel']}")
            row, status = link_eprel(*options["model"], number, http)
            log(f"EPREL {number} -> {row.manufacturer} {row.model}: {row.get_status_display()}"
                f"{' - ' + row.error if row.error else ''}")

        if options["model"]:
            models = [tuple(options["model"])]
        else:
            from device.models import ProductCache  # the inventory, one row per device
            qs = ProductCache.objects.exclude(model="")
            if options["owner"] is not None:
                qs = qs.filter(owner_id=options["owner"])
            models = qs.values_list("manufacturer", "model").distinct()

        counts, unidentified = refresh(models, http, max_age_days=options["max_age"], log=log)

        summary = ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())) or "nothing to do"
        self.stdout.write(self.style.SUCCESS(f"Model data refreshed ({summary})."))
        if unidentified:
            log(f"{len(unidentified)} model(s) with no data from any source. Phones and tablets from June 2025 "
                "can be linked to EPREL with --model MANUFACTURER MODEL --eprel NUMBER:")
            for manufacturer, model in unidentified:
                log(f"  {manufacturer} | {model}")

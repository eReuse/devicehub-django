from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from eraee.catalog_loader import CATALOG_DIR, DEFAULT_SOURCE, catalog_files, load_catalog
from eraee.models import WasteCatalogEntry


class Command(BaseCommand):
    help = (
        "Load the e-RAEE catalogs (one CSV per catalog: code,label,parent_code,use). "
        "Idempotent: updates labels, adds new codes and deactivates the codes "
        "that are no longer in the file."
    )

    def add_arguments(self, parser):
        parser.add_argument('directory', nargs='?', default=str(CATALOG_DIR))
        parser.add_argument(
            '--source', default=DEFAULT_SOURCE,
            help="Where the CSVs come from, stored with each entry.",
        )

    def handle(self, directory, source, **options):
        if not Path(directory).is_dir():
            raise CommandError(f"{directory} is not a directory")

        files = catalog_files(directory, set(WasteCatalogEntry.Catalog.values))
        if not files:
            raise CommandError(f"No catalog CSVs in {directory}")

        for path in files:
            with transaction.atomic():
                created, updated, deactivated = load_catalog(
                    WasteCatalogEntry, path.stem, path, source)
            self.stdout.write(f"{path.stem:18} +{created} ~{updated} -{deactivated}")

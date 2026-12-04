from django.db import migrations

from eraee.catalog_loader import CATALOG_DIR, catalog_files, load_catalog


def load(apps, schema_editor):
    WasteCatalogEntry = apps.get_model('eraee', 'WasteCatalogEntry')
    known = {c[0] for c in WasteCatalogEntry._meta.get_field('catalog').choices}
    for path in catalog_files(CATALOG_DIR, known):
        load_catalog(WasteCatalogEntry, path.stem, path)


def unload(apps, schema_editor):
    apps.get_model('eraee', 'WasteCatalogEntry').objects.all().delete()


class Migration(migrations.Migration):
    """Fill the e-RAEE catalogs on a new deployment. Later catalog updates
    are loaded with ``manage.py load_eraee_catalogs``."""

    dependencies = [
        ('eraee', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(load, unload),
    ]

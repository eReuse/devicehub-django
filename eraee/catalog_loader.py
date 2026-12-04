"""Load the e-RAEE catalogs from ``eraee/catalogs/*.csv``.

Shared by ``manage.py load_eraee_catalogs`` and the data migration that fills
the catalogs on a new deployment, so it takes the model as an argument (the
migration passes its historical model).
"""

import csv
from pathlib import Path

CATALOG_DIR = Path(__file__).resolve().parent / 'catalogs'
DEFAULT_SOURCE = 'servicio.mapa.gob.es/raee-service XSD'


def load_catalog(model, catalog, path, source=DEFAULT_SOURCE):
    """Make the active entries of ``catalog`` exactly the rows of ``path``.

    New codes are added, changed labels are updated and codes that are no
    longer in the file are deactivated (never deleted: data may still use
    them). Returns ``(created, updated, deactivated)``.
    """
    with open(path, newline='', encoding='utf-8') as f:
        rows = {r['code']: r for r in csv.DictReader(f)}

    existing = {e.code: e for e in model.objects.filter(catalog=catalog)}
    new, changed = [], []
    for code, row in rows.items():
        values = {
            'label': row['label'][:500],
            'parent_code': row.get('parent_code') or '',
            'use': row.get('use') or '',
            'active': True,
        }
        entry = existing.get(code)
        if entry is None:
            new.append(model(catalog=catalog, code=code, source=source, **values))
        elif any(getattr(entry, k) != v for k, v in values.items()):
            for k, v in values.items():
                setattr(entry, k, v)
            entry.source = source
            changed.append(entry)

    model.objects.bulk_create(new, batch_size=1000)
    model.objects.bulk_update(
        changed, ['label', 'parent_code', 'use', 'active', 'source'], batch_size=1000)
    gone = [e.pk for code, e in existing.items() if e.active and code not in rows]
    model.objects.filter(pk__in=gone).update(active=False)
    return len(new), len(changed), len(gone)


def catalog_files(directory, known):
    return sorted(p for p in Path(directory).glob('*.csv') if p.stem in known)

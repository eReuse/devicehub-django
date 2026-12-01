"""Fill and refresh ModelData from the external sources (see sources.py). Used by refresh_model_data."""
from collections import Counter
from datetime import timedelta

from django.utils import timezone

from modeldata import sources
from modeldata.models import ModelData

S, ST = ModelData.Source, ModelData.Status


def _endoflife_match(items, product, manufacturer, model):
    cycle = sources.endoflife_cycle(items, manufacturer, model)
    return (f"{product}#{cycle.get('cycle')}", sources.endoflife_data(product, cycle)) if cycle else None


def _energystar_match(items, key, manufacturer, model):
    match = sources.energystar_match(items, manufacturer, model)
    return (match["id"], sources.energystar_data(match)) if match else None


# Sources downloaded as lists and matched locally: list key for a brand (None: the source does not cover
# it), how to download that list, how to find the model in it -> (reference, data) or None.
LIST_SOURCES = {
    S.ENDOFLIFE: (lambda b: sources.ENDOFLIFE_PRODUCTS.get(b),
                  lambda http, key: http.get_json(f"{sources.ENDOFLIFE}/{key}.json"),
                  _endoflife_match),
    S.ENERGYSTAR: (lambda b: "computers-v9",
                   lambda http, key: sources.energystar_rows(http),
                   _energystar_match),
}


def _is_fresh(row, now, max_age):
    """Found or not found recently enough: errors are always retried."""
    return bool(row.fetched_at) and row.status != ST.ERROR and now - row.fetched_at < max_age


def _save(row, now, status, data=None, reference=None, error=""):
    row.status, row.error, row.fetched_at = status, error[:500], now
    if data is not None:
        row.data = data
    if reference is not None:
        row.reference = reference
    row.save()


def _fetch_eprel(row, http, now):
    try:
        record = sources.eprel_record(http, row.reference)
    except Exception as e:  # network, HTTP status, invalid JSON
        _save(row, now, ST.ERROR, error=f"{type(e).__name__}: {e}")
        return ST.ERROR
    _save(row, now, ST.OK if record else ST.NOT_FOUND, data=record or {})
    return row.status


def link_eprel(manufacturer, model, number, http, now=None):
    """Link a model to its EPREL registration number (from the label QR code or the box) and fetch it."""
    b, m = sources.model_key(manufacturer, model)
    if not (b and m):
        raise ValueError("Manufacturer and model are needed")
    row, _ = ModelData.objects.get_or_create(manufacturer=b, model=m, source=S.EPREL)
    row.reference = number
    return row, _fetch_eprel(row, http, now or timezone.now())


def refresh(models, http, max_age_days=30, now=None, log=None):
    """Refresh what is missing or stale for these (manufacturer, model) pairs, as found in the inventory.

    endoflife.date and ENERGY STAR are looked up for every model they may cover (each list is downloaded
    at most once per run); EPREL only for models already linked to a registration number.
    Returns (counts, models with nothing found in any source)."""
    now, max_age, log = now or timezone.now(), timedelta(days=max_age_days), log or (lambda msg: None)
    keys = {}
    for manufacturer, model in models:
        key = sources.model_key(manufacturer, model)
        if all(key):
            keys.setdefault(key, (manufacturer, model))

    counts, lists, unidentified = Counter(), {}, []
    for (b, m), (manufacturer, model) in sorted(keys.items()):
        rows = {r.source: r for r in ModelData.objects.filter(manufacturer=b, model=m)}

        for source, (list_key, download, match) in LIST_SOURCES.items():
            key = list_key(b)
            if not key:
                continue
            row = rows.get(source) or ModelData(manufacturer=b, model=m, source=source)
            rows[source] = row
            if _is_fresh(row, now, max_age):
                counts["fresh"] += 1
                continue
            if (source, key) not in lists:  # one download per list and run, also when it fails
                try:
                    lists[source, key] = download(http, key) or []
                except Exception as e:
                    lists[source, key] = e
            items = lists[source, key]
            if isinstance(items, Exception):
                _save(row, now, ST.ERROR, error=f"{type(items).__name__}: {items}")
            else:
                found = match(items, key, manufacturer, model)
                if found:
                    _save(row, now, ST.OK, found[1], found[0])
                else:
                    _save(row, now, ST.NOT_FOUND, {}, "")
            counts[f"{source} {row.status}"] += 1
            if row.status != ST.NOT_FOUND:
                log(f"{row.get_source_display()}  {manufacturer} {model}: {row.get_status_display()}"
                    f"{' (' + row.reference + ')' if row.reference else ''}{' - ' + row.error if row.error else ''}")

        row = rows.get(S.EPREL)
        if row and row.reference:
            if _is_fresh(row, now, max_age):
                counts["fresh"] += 1
            else:
                status = _fetch_eprel(row, http, now)
                counts[f"eprel {status}"] += 1
                log(f"EPREL {row.reference}  {manufacturer} {model}: {row.get_status_display()}"
                    f"{' - ' + row.error if row.error else ''}")

        if not any(r.status == ST.OK for r in rows.values()):
            unidentified.append((manufacturer, model))
    return counts, unidentified

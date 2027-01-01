"""Aggregated activity and impact of one institution over a period.

Read-only, and the result holds only totals: no identifiers, serial numbers,
lots, e-mails or user names. The command uses it today; a view or an API
endpoint can call ``build_report`` in the same way.
"""
import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.db.models import Min, Q
from django.utils import timezone, translation
from django.utils.translation import gettext

from action.models import DeviceLog, State, StateDefinition
from device.models import ProductCache
from evidence.models import RootAlias, SystemProperty
from lot.models import DeviceBeneficiary, DeviceLot, Lot, LotProperty

FACTORS_FILE = Path(__file__).with_name("factors.json")
DEFAULT_COUNTRY = "ES"
DONOR_NAME_PROPERTY = "donor_name"

# What a state means for the report.
ROLES = (
    "received", "review", "blocked", "refurbished", "delivered",
    "recycling", "recycled",
)
# A device that is ready for reuse will be reused, so it counts as such from
# that moment, before its delivery.
REUSE = {"refurbished", "delivered"}
END_OF_LIFE = {"recycling", "recycled"}

# Roles of the states of create_default_states, by name. Institutions define
# their own states, so the caller can add others or change these.
DEFAULT_STATE_ROLES = {
    "RECEIVED": "received",
    "INSPECTED": "review",
    "DATA ERASED": "review",
    "FOR REPAIR": "review",
    "REPAIRED": "review",
    "FOR UPGRADE": "review",
    "UPGRADED": "review",
    "SOFTWARE INSTALLED": "review",
    "TESTED": "review",
    "FOR DELIVERY": "refurbished",
    "DELIVERED": "delivered",
    "FOR RECYCLING": "recycling",
    "RECYCLED": "recycled",
    # Defaults until December 2026
    "INBOX": "received",
    "VISUAL INSPECTION": "review",
    "REPAIR": "review",
    "INSTALL": "review",
    "TEST": "review",
    "PACKAGING": "refurbished",
    "DONATION": "delivered",
    "DISMANTLE": "recycling",
}

CATEGORIES = ("desktop", "laptop", "smartphone", "tablet", "other")
# The same categories in the Open Repair Data Standard. "other" has none: it
# mixes products that the standard keeps apart, such as printers and screens.
# https://github.com/openrepair/datastandard
ORDS_VERSION = "0.3"
ORDS_CATEGORIES = {
    "desktop": {"id": 4, "name": "Desktop computer"},
    "laptop": {"id": 16, "name": "Laptop"},
    "smartphone": {"id": 19, "name": "Mobile"},
    "tablet": {"id": 30, "name": "Tablet"},
    "other": None,
}
TYPE_CATEGORY = {
    "desktop": "desktop", "allinone": "desktop", "microtower": "desktop",
    "pizzabox": "desktop", "lunchbox": "desktop", "tower": "desktop",
    "laptop": "laptop", "convertible": "laptop", "detachable": "laptop",
    "smartphone": "smartphone", "phone": "smartphone", "mobile": "smartphone",
    "tablet": "tablet",
}

# The messages that action.models and action.views write on a state change.
STATE_MESSAGES = (
    "<Created> State '{new}'. Previous State: '{prev}'",
    "<Updated> State '{new}' restored after removing the alias. Previous State: '{prev}'",
    "<Updated> State '{new}' after merging with '{root}'. Previous State: '{prev}'",
)
# Translations of the first one in earlier versions, still in old logs.
PAST_STATE_MESSAGES = (
    "<Created>Estado '{new}'. Estado anterior: '{prev}'",
    "<Created>Estat \"{new}\". Estat anterior: '{prev}'",
)


class ReportError(ValueError):
    pass


def parse_period(text):
    """'2026', '2026-S1' or '2026-11' -> (start, end), end excluded."""
    match = re.fullmatch(r"((?:19|20)[0-9]{2})(?:-(?:[Ss]([12])|(0[1-9]|1[0-2])))?", text)
    if not match:
        raise ReportError(
            f"Invalid period '{text}': use YYYY, YYYY-S1, YYYY-S2 or YYYY-MM."
        )
    year = int(match[1])
    if match[2]:
        first, months = (1 if match[2] == "1" else 7), 6
    elif match[3]:
        first, months = int(match[3]), 1
    else:
        first, months = 1, 12
    after = first + months
    end = datetime(year + 1, 1, 1) if after > 12 else datetime(year, after, 1)
    return datetime(year, first, 1), end


def configured_state_roles():
    """{state name: role} from DEVICEHUB_IMPACT_STATES, "role=state,role=state"."""
    roles = {}
    for item in filter(None, (i.strip() for i in settings.IMPACT_STATES.split(","))):
        role, sep, name = (part.strip() for part in item.partition("="))
        if role not in ROLES or not name:
            raise ReportError(f"DEVICEHUB_IMPACT_STATES: '{item}' is not ROLE=STATE.")
        roles[name] = role
    return roles


def resolve_states(institution, pairs=()):
    """Default and configured roles plus [(role, state name or order number)] -> {name: role}.

    The defaults that the institution does not have now are kept, because its
    log can still name them.
    """
    definitions = list(StateDefinition.objects.filter(institution=institution))
    names = {d.state for d in definitions}
    by_order = defaultdict(list)
    for d in definitions:
        by_order[str(d.order)].append(d.state)

    chosen = {}
    for role, value in pairs:
        if role not in ROLES:
            raise ReportError(f"Unknown role '{role}': use one of {', '.join(ROLES)}.")
        if value in names:
            name = value
        elif len(by_order.get(value, [])) == 1:
            name = by_order[value][0]
        else:
            raise ReportError(
                f"'{institution.name}' has no state '{value}'. Its states are: "
                + ", ".join(f"{d.order}={d.state}" for d in definitions)
            )
        if chosen.get(name, role) != role:
            raise ReportError(f"State '{name}' has two roles.")
        chosen[name] = role
    mapping = {**DEFAULT_STATE_ROLES, **configured_state_roles(), **chosen}
    if not any(mapping.get(name) in REUSE for name in names):
        raise ReportError(
            f"No state of '{institution.name}' means ready for reuse or delivered: "
            "use --state refurbished=STATE. Its states are: "
            + ", ".join(f"{d.order}={d.state}" for d in definitions)
        )
    return mapping


def _state_patterns():
    """Regexes for the state messages in every language of the interface.

    DeviceLog keeps the text already translated to the language of the user
    who made the change.
    """
    messages = {*STATE_MESSAGES, *PAST_STATE_MESSAGES}
    for language, _name in settings.LANGUAGES:
        with translation.override(language):
            messages.update(gettext(message) for message in STATE_MESSAGES)
    patterns = set()
    for message in messages:
        regex = re.escape(message)
        for field in ("new", "prev", "root"):
            group = "(?P<new>.+?)" if field == "new" else ".*"
            regex = regex.replace(re.escape("{%s}" % field), group)
        patterns.add(regex)
    return [re.compile(p, re.DOTALL) for p in sorted(patterns)]


def _state_in(event, patterns):
    for pattern in patterns:
        match = pattern.fullmatch(event.strip())
        if match:
            return match["new"]
    return None


def state_histories(institution, roots=None):
    """{root: [(date, state name)]}, oldest first.

    Built from DeviceLog; the State row, which only has the last change, is
    added when the log does not end in it. ``roots`` limits it to those devices.
    """
    root_of = dict(
        RootAlias.objects.filter(owner=institution).values_list("alias", "root")
    )
    root_of_uuid = {
        uuid: root_of.get(value, value)
        for uuid, value in SystemProperty.objects.filter(owner=institution)
        .values_list("uuid", "value")
    }
    patterns = _state_patterns()
    histories = defaultdict(list)
    logs = (
        DeviceLog.objects.filter(institution=institution)
        .order_by("date", "pk").values_list("snapshot_uuid", "date", "event")
    )
    for uuid, date, event in logs.iterator():
        root = root_of_uuid.get(uuid)
        if roots is not None and root not in roots:
            continue
        name = _state_in(event, patterns) if root else None
        if name:
            histories[root].append((date, name))
    for root, date, name in State.live(institution).values_list(
        "root", "date", "state_definition__state"
    ):
        if roots is not None and root not in roots:
            continue
        if not histories[root] or histories[root][-1][1] != name:
            histories[root].append((date, name))
            histories[root].sort(key=lambda item: item[0])
    return histories


def first_seen(institution):
    """{root: date of its first evidence}."""
    root_of = dict(
        RootAlias.objects.filter(owner=institution).values_list("alias", "root")
    )
    seen = {}
    for value, date in (
        SystemProperty.objects.filter(owner=institution)
        .values_list("value").annotate(first=Min("created"))
    ):
        root = root_of.get(value, value)
        if root not in seen or date < seen[root]:
            seen[root] = date
    return seen


def _localdate(date):
    return (timezone.localtime(date) if timezone.is_aware(date) else date).date()


def donation_lots(institution, ids=(), donors=(), period=None):
    """The lots given by id, or those of the donors given by e-mail.

    ``period`` keeps the ones registered in it. The e-mail is all that
    DeviceHub knows about a donor, so it must match exactly, except for case.
    """
    lots = Lot.objects.filter(owner=institution)
    if ids:
        found = set(lots.filter(pk__in=ids).values_list("pk", flat=True))
        missing = sorted(set(ids) - found)
        if missing:
            raise ReportError(
                f"'{institution.name}' has no lot with id {', '.join(map(str, missing))}.")
        lots = lots.filter(pk__in=ids)
    else:
        match = Q()
        for email in donors:
            if not lots.filter(donor__email__iexact=email).exists():
                raise ReportError(f"No lot of '{institution.name}' has the donor '{email}'.")
            match |= Q(donor__email__iexact=email)
        lots = lots.filter(match).distinct()
    if period:
        start, end = period
        if settings.USE_TZ:
            start, end = timezone.make_aware(start), timezone.make_aware(end)
        lots = lots.filter(created__gte=start, created__lt=end)
    lots = list(lots.order_by("created", "pk"))
    if not lots:
        raise ReportError("None of these lots was registered in the period.")
    return lots


def donor_name_of(lots):
    """The name of the donor: the property "donor_name" of its latest lot.

    A donor is only an e-mail, which must not be shown.
    """
    return (
        LotProperty.objects.filter(lot__in=lots, key=DONOR_NAME_PROPERTY)
        .order_by("-lot__created", "-lot").values_list("value", flat=True).first()
    )


def _roots_by_lot(institution, lots):
    root_of = dict(
        RootAlias.objects.filter(owner=institution).values_list("alias", "root")
    )
    roots = {lot.pk: set() for lot in lots}
    for lot_id, device in DeviceLot.objects.filter(lot__in=lots).values_list(
        "lot_id", "device_id"
    ):
        roots[lot_id].add(root_of.get(device, device))
    return roots


def _beneficiaries(institution, roots):
    """How many beneficiaries have received some of these devices."""
    root_of = dict(
        RootAlias.objects.filter(owner=institution).values_list("alias", "root")
    )
    return len({
        email.lower()
        for email, device in DeviceBeneficiary.objects.filter(
            beneficiary__lot__owner=institution,
            status=DeviceBeneficiary.Status.DELIVERED,
        ).values_list("beneficiary__email", "device_id")
        if root_of.get(device, device) in roots
    })


def _first_entry(history, roles, mapping):
    return next((date for date, name in history if mapping.get(name) in roles), None)


def load_factors(path=None):
    with open(path or FACTORS_FILE, encoding="utf-8") as f:
        factors = json.load(f)
    for key in ("version", "scenario_presets", "categories", "sources"):
        if key not in factors:
            raise ReportError(f"The factors file has no '{key}'.")
    return factors


def _factor(factors, category, country):
    entry = factors["categories"].get(category)
    if not entry:
        return None
    by_country = entry["by_country"]
    used = country if country in by_country else DEFAULT_COUNTRY
    if used not in by_country:
        return None
    return {**entry, **by_country[used], "country": used}


def net_avoided(impact_rows, share):
    """kg CO2e avoided if ``share`` % of the devices replaced a new one.

    The rest gave access to someone who would have had no device, so the
    electricity of their use is an addition. Negative = net addition.
    """
    s = share / 100
    return sum(
        r["count"] * (s * r["avoided_kg"] - (1 - s) * (r["access_kg"] or 0))
        for r in impact_rows
    )


def build_report(institution, start, end, state_roles, type_map=None, factors=None,
                 lots=None, donor_name=None):
    """Totals for ``start`` <= date < ``end``; see README for the definitions.

    With ``lots`` it follows the devices of those donations until now, whatever
    the date of each change; the period, which can be None, is only shown.
    """
    factors = factors or load_factors()
    type_map = {**TYPE_CATEGORY, **{k.lower(): v for k, v in (type_map or {}).items()}}
    used = {
        state_roles.get(name) for name in
        StateDefinition.objects.filter(institution=institution)
        .values_list("state", flat=True)
    }
    period = start and {"start": start.date().isoformat(), "end": end.date().isoformat()}
    now = timezone.now()
    if lots is not None:
        start, end = None, now
    elif settings.USE_TZ:
        start, end = timezone.make_aware(start), timezone.make_aware(end)

    category = {
        root: type_map.get((kind or "").strip().lower(), "other")
        for root, kind in ProductCache.objects.filter(owner=institution)
        .values_list("root", "type")
    }
    seen = first_seen(institution)
    lot_roots = _roots_by_lot(institution, lots or [])
    if lots is not None:
        seen = {root: seen.get(root) for root in set().union(*lot_roots.values())}
    histories = state_histories(institution, None if lots is None else set(seen))

    indicators = (
        ("refurbished", REUSE),
        ("delivered", {"delivered"}),
        ("recycling", END_OF_LIFE),
        ("recycled", {"recycled"}),
    )
    counts = {k: Counter() for k in ("received", *(k for k, _roles in indicators))}
    stock = Counter()
    unmapped = Counter()
    reused_roots, recycling_roots = set(), set()
    reused_before = 0

    for root, date_seen in seen.items():
        if date_seen and date_seen >= end:
            continue
        cat = category.get(root, "other")
        if start is None or date_seen >= start:
            counts["received"][cat] += 1

        history = [item for item in histories.get(root, []) if item[0] < end]
        last = history[-1][1] if history else None
        role = state_roles.get(last)
        if role:
            stock[role] += 1
        else:
            unmapped[last or "-"] += 1

        # Each device counts once per indicator, in the period when it first
        # got there, and only if it has not gone back by the end of it. What
        # was delivered has been reused, whatever happens to it later.
        delivered = _first_entry(history, {"delivered"}, state_roles) is not None
        if role in REUSE or delivered:
            reused_roots.add(root)
        if role in END_OF_LIFE:
            recycling_roots.add(root)
        for key, roles in indicators:
            entry = _first_entry(history, roles, state_roles)
            stays = role in roles or (delivered and roles <= REUSE)
            if entry and (start is None or entry >= start) and stays:
                counts[key][cat] += 1
                if key == "recycling" and delivered:
                    reused_before += 1

    country = (institution.country or DEFAULT_COUNTRY).upper()
    impact, without_factor = [], 0
    for cat in CATEGORIES:
        n = counts["refurbished"][cat]
        factor = _factor(factors, cat, country)
        if n and factor:
            impact.append({
                "category": cat, "count": n,
                "avoided_kg": factor["avoided_kg"],
                "access_kg": factor["access_kg"],
                "weight_kg": factor["weight_kg"],
                "reuse_hours": factor.get("reuse_hours"),
                "factor_country": factor["country"],
            })
        else:
            without_factor += n

    undated = set(
        DeviceBeneficiary.objects.filter(
            beneficiary__lot__owner=institution,
            status=DeviceBeneficiary.Status.DELIVERED,
        ).values_list("device_id", flat=True)
    )
    if lots is not None:
        root_of = dict(
            RootAlias.objects.filter(owner=institution).values_list("alias", "root")
        )
        undated = {root_of.get(device, device) for device in undated} & set(seen)

    def work(key, field):
        return round(sum(
            n * factors["categories"].get(cat, {}).get(field, 0)
            for cat, n in counts[key].items()))

    reused, wasted = (sum(counts[k].values()) for k in ("refurbished", "recycling"))
    # The second life of these has ended: it does not make reuse less successful.
    wasted -= reused_before
    hours = round(sum(r["count"] * (r["reuse_hours"] or 0) for r in impact))

    def total(field):
        return sum(r["count"] * (r[field] or 0) for r in impact)

    return {
        "schema": "ereuse-impact-report/2",
        "institution": institution.name,
        "country": country,
        "period": period,
        "donation": None if lots is None else {
            "name": donor_name or donor_name_of(lots)
            or (lots[0].name if len(lots) == 1 else None),
            "followed_until": _localdate(now).isoformat(),
            "lots": [
                {
                    "id": lot.pk,
                    "name": lot.name,
                    "registered": _localdate(lot.created).isoformat(),
                    "devices": len(lot_roots[lot.pk]),
                    "refurbished": len(lot_roots[lot.pk] & reused_roots),
                    "recycling": len(lot_roots[lot.pk] & recycling_roots),
                }
                for lot in lots
            ],
        },
        "activity": {
            key: {"total": sum(c.values()),
                  "by_category": {k: c[k] for k in CATEGORIES if c[k]}}
            for key, c in counts.items()
            if key in ("received", "refurbished") or key in used or c
        },
        "indicators": {
            "reuse_rate_percent":
                round(100 * reused / (reused + wasted), 1) if reused + wasted else None,
            "work_hours": {
                "reuse": work("refurbished", "technician_hours"),
                "recycling": work("recycling", "recycling_hours"),
            },
            "recycled_after_reuse": reused_before,
            "beneficiaries": _beneficiaries(institution, set(seen)) if lots else None,
        },
        "stock_at_end": {role: stock[role] for role in ROLES if role in used or stock[role]},
        "impact": {
            "delivered": sum(
                counts["delivered"][r["category"]] for r in impact),
            "devices": sum(r["count"] for r in impact),
            "devices_without_factor": without_factor,
            "by_category": impact,
            "weight_kg": round(total("weight_kg"), 1),
            "reuse_hours": hours,
            "scenarios": [
                {"replaced_new_percent": share,
                 "avoided_kg_co2e": round(net_avoided(impact, share), 1)}
                for share in factors["scenario_presets"]
            ],
        },
        "quality": {
            "devices_in_unmapped_state": sum(unmapped.values()),
            "delivered_to_beneficiary_undated": len(undated),
        },
        "ords": {"version": ORDS_VERSION, "categories": ORDS_CATEGORIES},
        "factors": {"version": factors["version"], "sources": factors["sources"]},
    }

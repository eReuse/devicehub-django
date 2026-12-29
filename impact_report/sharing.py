"""Addresses of reports that can be opened without an account.

They only work if DEVICEHUB_IMPACT_PUBLIC_LINKS is active. The token has the day
when it was made and a signature derived from SECRET_KEY, so nothing has to be
stored and nobody can guess or extend it. It stops working after
DEVICEHUB_IMPACT_LINK_DAYS, if the lot is deleted and, for the report of a
donor, if the donor of the lot is removed or its e-mail changes.

It does not contain the id of the donor, which would also open the page where
the donor accepts the lot.
"""
from datetime import date, timedelta

from django.conf import settings
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.http import base36_to_int, int_to_base36
from django.utils.timezone import now

LOT, DONOR = "lot", "donor"


def _token(day, kind, *ids):
    value = ":".join(map(str, (day, kind, *ids)))
    signature = salted_hmac("impact_report.sharing", value, algorithm="sha256").hexdigest()
    return f"{int_to_base36(day)}-{signature[:40]}"


def _today():
    return now().date().toordinal()


def lot_token(lot, day=None):
    return _token(day or _today(), LOT, lot.pk)


def donor_token(donor, day=None):
    return _token(day or _today(), DONOR, donor.lot_id, donor.pk, donor.email.lower())


def valid_until():
    """Last day of the addresses made today."""
    return date.fromordinal(_today()) + timedelta(days=settings.IMPACT_LINK_DAYS)


def _day_of(token):
    """The day when the token was made, or None if it is not valid now."""
    try:
        day = base36_to_int(token.partition("-")[0])
    except ValueError:
        return None
    return day if 0 <= _today() - day <= settings.IMPACT_LINK_DAYS else None


def find_shared(lot, token):
    """(True, donor or None) if the token opens a report of this lot, or (False, None)."""
    day = _day_of(token)
    if day is None:
        return False, None
    if constant_time_compare(lot_token(lot, day), token):
        return True, None
    for donor in lot.donor_set.all():
        if constant_time_compare(donor_token(donor, day), token):
            return True, donor
    return False, None

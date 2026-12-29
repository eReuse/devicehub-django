"""Addresses of reports that can be opened without an account.

The token is derived from SECRET_KEY, so nothing has to be stored and nobody
can guess it. It does not contain the id of the donor, which would also open
the page where the donor accepts the lot. The address stops working if the lot
is deleted and, for the report of a donor, if the donor of the lot is removed.
"""
from django.utils.crypto import constant_time_compare, salted_hmac

LOT, DONOR = "lot", "donor"


def _token(kind, *ids):
    value = ":".join(map(str, (kind, *ids)))
    return salted_hmac("impact_report.sharing", value, algorithm="sha256").hexdigest()[:40]


def lot_token(lot):
    return _token(LOT, lot.pk)


def donor_token(donor):
    return _token(DONOR, donor.lot_id, donor.pk)


def donor_with_token(lot, token):
    return next(
        (d for d in lot.donor_set.all() if constant_time_compare(donor_token(d), token)),
        None,
    )


def is_lot_token(lot, token):
    return constant_time_compare(lot_token(lot), token)

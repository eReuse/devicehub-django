from django import template

from eraee.models import InstitutionWasteRegistration
from eraee.report import format_kg

register = template.Library()


@register.filter
def eraee_active(institution):
    """The organization uses e-RAEE (for templates of other apps, such as the
    donor pages of a lot)."""
    return InstitutionWasteRegistration.is_active(institution)


@register.filter
def eraee_can_declare(user):
    """The user may prepare and send e-RAEE declarations."""
    return InstitutionWasteRegistration.can_declare(user)


@register.filter
def kg(value):
    """A weight without trailing zeros: ``4.400`` → ``4.4``."""
    return '' if value is None else format_kg(value)

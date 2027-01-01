#!/usr/bin/env python3
import logging
from django.core.management.base import BaseCommand
from django.utils.translation import gettext_lazy as _
from action.models import StateDefinition, Institution

logger = logging.getLogger('django')


# Opt-in workflow states, appended after the institution's existing ones,
# as (name, description).
# INITIAL_STATE is not here: add_institution (and the data migration for
# older institutions) already creates it. State names are user-defined
# data, so they are not translated.
#
# A state is a stable condition of the device, not an action: actions
# (inspect, repair, install...) are the transitions between states. Each
# name says what the last action achieved (REPAIRED) or, after a decision,
# which action comes next (FOR REPAIR); the description says what is
# pending.
DEFAULT_STATES = [
    ("INSPECTED", _("Inspected and graded, working; pending data erasure.")),
    ("DATA ERASED", _("Data erased from all its storage; pending upgrade or software installation.")),
    ("FOR REPAIR", _("Not working; candidate for repair.")),
    ("REPAIRED", _("Repaired; pending verification.")),
    ("FOR UPGRADE", _("Working; candidate for upgrade (memory, storage...).")),
    ("UPGRADED", _("Upgraded; pending verification.")),
    ("SOFTWARE INSTALLED", _("Operating system and software installed; pending testing.")),
    ("TESTED", _("Passed functional testing; pending cleaning, labelling and packing.")),
    ("FOR DELIVERY", _("Prepared for reuse: cleaned, labelled and packed; pending delivery.")),
    ("DELIVERED", _("Delivered or donated to a beneficiary.")),
    ("FOR RECYCLING", _("Not fit for reuse; to be dismantled for spare parts or sent to e-waste treatment.")),
    ("RECYCLED", _("Handed over to an authorised recycler, who takes charge of its treatment.")),
]


class Command(BaseCommand):
    help = 'Add the default StateDefinitions to a given institution.'

    def add_arguments(self, parser):
        parser.add_argument('institution_name', type=str, help='The name of the institution')

    def handle(self, *args, **kwargs):
        institution_name = kwargs['institution_name']
        institution = Institution.objects.filter(name=institution_name).first()

        if not institution:
            txt = "No institution found for: %s. Please create an institution first"
            logger.error(txt, institution_name)
            self.stdout.write(self.style.ERROR(txt % institution_name))
            return

        for state, description in DEFAULT_STATES:
            created = StateDefinition.objects.get_or_create(
                institution=institution,
                state=state,
                defaults={'description': description},
            )[1]
            if created:
                self.stdout.write(self.style.SUCCESS(f'Successfully created state: {state}'))
            else:
                self.stdout.write(self.style.WARNING(f'State already exists: {state}'))

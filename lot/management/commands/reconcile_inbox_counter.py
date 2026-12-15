import logging

from django.core.management.base import BaseCommand, CommandError

from lot.models import InboxCounter
from user.models import Institution

logger = logging.getLogger('django')


class Command(BaseCommand):
    help = (
        "Recount the Inbox badge of each institution and fix the stored "
        "value if it drifted. The database triggers keep it up to date on "
        "every write, so a correction means something bypassed them (a "
        "trigger disabled or a row edited by hand) and is worth looking "
        "into. Idempotent and safe to run with the service up."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--owner',
            type=int,
            default=None,
            help='Institution id to scope the recount to (default: all).',
        )

    def handle(self, *args, **options):
        institutions = Institution.objects.order_by('pk')
        owner_id = options.get('owner')
        if owner_id is not None:
            institutions = institutions.filter(pk=owner_id)
            if not institutions.exists():
                raise CommandError(f'No institution with id {owner_id}')

        fixed = 0
        for institution in institutions:
            stored, value = InboxCounter.recount(institution)
            if stored != value:
                fixed += 1
                msg = (f'Inbox counter of {institution.name} '
                       f'(id {institution.pk}): {stored} -> {value}')
                logger.warning(msg)
                self.stdout.write(self.style.WARNING(msg))

        self.stdout.write(self.style.SUCCESS(
            f'Inbox counters checked; {fixed} corrected.'
        ))

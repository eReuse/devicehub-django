import logging

from django.core.management.base import BaseCommand, CommandError

from device.models import Device
from user.models import Institution, InstitutionCache

logger = logging.getLogger('django')


class Command(BaseCommand):
    help = (
        "Recount the values of InstitutionCache from their source and fix "
        "the stored ones that drifted. A correction means some write "
        "bypassed the code that maintains the cache and is worth looking "
        "into. Idempotent and safe to run with the service up."
    )

    # Writes that land while counting make an attempt void; count again.
    max_attempts = 3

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

        checked = fixed = skipped = 0
        for institution in institutions:
            checked += 1
            name = f'{institution.name} (id {institution.pk})'
            for _attempt in range(self.max_attempts):
                # Count without the lock, so a long count never blocks the
                # institution's writes; the conditional write keeps it safe.
                stored = InstitutionCache.get_inbox(institution)
                total = Device.count_unassigned(institution)
                if stored == total:
                    break
                if InstitutionCache.reconcile_inbox(
                        institution, stored, total):
                    fixed += 1
                    self._warn(f'inbox_count of {name}: {stored} -> {total}')
                    break
            else:
                skipped += 1
                self._warn(
                    f'inbox_count of {name} kept changing while counting; '
                    'not corrected, run the command again.')

        self.stdout.write(self.style.SUCCESS(
            f'{checked} institution(s) checked; {fixed} corrected, '
            f'{skipped} skipped.'
        ))

    def _warn(self, msg):
        logger.warning(msg)
        self.stdout.write(self.style.WARNING(msg))

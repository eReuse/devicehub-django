"""Shared plumbing for the live sidebar counters (Inbox, states, ...).

Each counter keeps its exact value in a table of its own, maintained by
database triggers, and announces changes on one Postgres channel with a
``<topic>:<institution_id>`` payload. Only the pieces every counter shares
live here; the definition of each counter stays with its own model.

The SQL side is in dashboard/migrations/0001_counters_infrastructure.py:

- ``dhub_counters_lock(owner_ids bigint[])`` takes one transaction-scoped
  advisory lock per institution. Every counter of every topic takes this
  same lock before it looks at anything, so all counter writes of one
  institution run one at a time until commit. One shared lock, rather than
  one per counter, is what makes a deadlock between counters impossible: a
  transaction touching the Inbox and several states only ever waits for a
  single resource per institution.
- ``dhub_counters_notify(topic text, owner_id bigint)`` sends the payload.

Postgres folds identical notifications of one transaction into one, so a
bulk import still notifies once per topic and institution.

Reading side: each topic registers a reader (``register()``), a plain sync
function ``reader(institution_id) -> {badge_name: value}``. The live hub
(dashboard/live.py) calls it when the topic's notification arrives and
sends every pair as an SSE event named ``badge_name``; a page element with
``sse-swap="<badge_name>"`` shows the value. A topic may feed several
badges (one per state and per state group, say), and aggregates such as a
group total belong in its reader, computed from the stored counters.

Nothing in this module imports a model, so any app can use it.
"""

import re

from django.db import connection

# Postgres channel of every counter. Hardcoded in the SQL of
# dashboard/migrations/0001_counters_infrastructure.py too: a migration must
# not import application code, so keep both in step.
COUNTERS_CHANNEL = "dhub_counters"


def is_supported():
    """True if counters are kept by triggers (Postgres only)."""
    return connection.vendor == "postgresql"


def lock_institution(institution_id):
    """Take the counters lock of ``institution_id`` until the transaction ends.

    Call it inside ``transaction.atomic()``, before reading what a counter
    counts, so no trigger can change it between the read and the write.
    """
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT dhub_counters_lock(ARRAY[%s]::bigint[])", [institution_id])


def notify(topic, institution_id):
    """Announce that ``topic`` changed for ``institution_id`` (on commit)."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT dhub_counters_notify(%s, %s)", [topic, institution_id])


def parse_payload(payload):
    """Split a ``<topic>:<institution_id>`` payload; None if malformed."""
    topic, sep, owner = payload.rpartition(":")
    if not sep or not topic or not owner.isdigit():
        return None
    return topic, int(owner)


_READERS = {}

# SSE event names end up in the page as sse-swap values.
_BADGE_NAME = re.compile(r"^[A-Za-z0-9_-]+$")


def register(topic, reader):
    """Make ``reader`` the source of ``topic``'s badges. Call from ready()."""
    if not topic:
        raise ValueError("a counter topic cannot be empty")
    _READERS[topic] = reader


def readers():
    """Registered ``{topic: reader}``."""
    return dict(_READERS)


def read_badges(reader, institution_id):
    """Run ``reader`` and render its values as badge texts.

    Zero renders as an empty string: Bootstrap hides an empty ``.badge``,
    which is what the templates do for a zero count on first render.
    """
    badges = {}
    for name, value in reader(institution_id).items():
        if not _BADGE_NAME.match(name):
            raise ValueError(f"invalid badge name {name!r}")
        badges[name] = str(value) if value else ""
    return badges

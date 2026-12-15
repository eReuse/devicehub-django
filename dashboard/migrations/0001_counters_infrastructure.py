from django.db import migrations


# SQL shared by every live sidebar counter (see dashboard/counters.py).
#
# The advisory lock key is (namespace, institution id), the two-int4 form.
# The namespace is an arbitrary constant that keeps these locks apart from
# any other advisory lock in the database. The institution id is cast to
# int4, which fails loudly past 2^31 institutions rather than colliding.
#
# The channel name is dashboard.counters.COUNTERS_CHANNEL, repeated here
# because a migration must not import application code.

INSTALL_SQL = r"""
CREATE OR REPLACE FUNCTION dhub_counters_lock(p_owners bigint[])
RETURNS void LANGUAGE plpgsql AS $$
DECLARE
    v_owner bigint;
BEGIN
    -- Ascending order, so two transactions locking several institutions
    -- cannot deadlock on each other.
    FOR v_owner IN
        SELECT DISTINCT o FROM unnest(p_owners) o
         WHERE o IS NOT NULL
         ORDER BY o
    LOOP
        PERFORM pg_advisory_xact_lock(83170, v_owner::int);
    END LOOP;
END $$;

CREATE OR REPLACE FUNCTION dhub_counters_notify(p_topic text, p_owner bigint)
RETURNS void LANGUAGE sql AS $$
    SELECT pg_notify('dhub_counters', p_topic || ':' || p_owner::text)
$$;
"""

UNINSTALL_SQL = r"""
DROP FUNCTION IF EXISTS dhub_counters_notify(text, bigint);
DROP FUNCTION IF EXISTS dhub_counters_lock(bigint[]);
"""


def install(apps, schema_editor):
    # Counters are kept by triggers only on Postgres.
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(INSTALL_SQL)


def uninstall(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(UNINSTALL_SQL)


class Migration(migrations.Migration):

    dependencies = []

    operations = [
        migrations.RunPython(install, uninstall),
    ]

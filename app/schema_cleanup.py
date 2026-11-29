"""Idempotent removal of retired integration settings from existing databases."""
from sqlalchemy import inspect


def remove_legacy_integration(connection):
    # The old non-null show_brain column has no server default. Leaving it in
    # place breaks insertion after settings restore once its ORM field is gone.
    columns = {column['name'] for column in inspect(connection).get_columns('app_settings')}
    for name in ('show_brain', 'brain_stats_url', 'brain_token'):
        if name in columns:
            connection.exec_driver_sql(f'ALTER TABLE app_settings DROP COLUMN "{name}"')

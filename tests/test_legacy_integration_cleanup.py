"""Upgrade old settings without losing unrelated data or breaking restore."""
from sqlalchemy import create_engine, inspect

from app.schema_cleanup import remove_legacy_integration
from app.schemas import AppSettingsOut, AppSettingsUpdate
from app.models import AppSettings
from sqlalchemy.orm import Session


def test_cleanup_existing_database_is_repeatable_and_allows_new_settings():
    engine = create_engine('sqlite://')
    with engine.begin() as connection:
        connection.exec_driver_sql('CREATE TABLE app_settings (id INTEGER PRIMARY KEY, title TEXT, show_brain BOOLEAN NOT NULL, brain_stats_url TEXT, brain_token TEXT)')
        connection.exec_driver_sql("INSERT INTO app_settings VALUES (1, 'Preserved', 1, 'http://example.invalid/stats', 'synthetic-token')")
        remove_legacy_integration(connection)
        remove_legacy_integration(connection)
        assert {c['name'] for c in inspect(connection).get_columns('app_settings')} == {'id', 'title'}
        assert connection.exec_driver_sql('SELECT title FROM app_settings').scalar() == 'Preserved'
        connection.exec_driver_sql("INSERT INTO app_settings (id, title) VALUES (2, 'Restored')")


def test_settings_contract_has_no_retired_integration():
    for schema in (AppSettingsOut, AppSettingsUpdate):
        assert not {'show_brain', 'brain_stats_url', 'brain_token'} & schema.model_fields.keys()


def test_upgrade_full_settings_table_then_restore_old_backup():
    engine = create_engine('sqlite://')
    AppSettings.__table__.create(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql('ALTER TABLE app_settings ADD COLUMN show_brain BOOLEAN NOT NULL DEFAULT 0')
        connection.exec_driver_sql('ALTER TABLE app_settings ADD COLUMN brain_stats_url TEXT')
        connection.exec_driver_sql('ALTER TABLE app_settings ADD COLUMN brain_token TEXT')
    with Session(engine) as session:
        session.add(AppSettings(title='Existing settings'))
        session.commit()
    with engine.begin() as connection:
        remove_legacy_integration(connection)
    with Session(engine) as session:
        existing = session.query(AppSettings).one()
        assert existing.title == 'Existing settings'
        session.delete(existing)
        session.flush()
        backup = AppSettingsOut.model_validate({'title': 'Restored', 'subtitle': '', 'accent_color': '#22c55e', 'show_brain': True, 'brain_token': 'synthetic'})
        restored = {k: v for k, v in backup.model_dump().items() if k in AppSettingsUpdate.model_fields}
        session.add(AppSettings(**restored))
        session.commit()
        assert session.query(AppSettings).one().title == 'Restored'

# Database migrations

Alembic migrations for the existing `tj_aigc` database live in this directory. Back up an
existing database before upgrading, and validate every revision against the SQLAlchemy models
and the automated repository tests.

`20260904_03` follows `20260722_02` and only adds `chat_session_memory`.
The composite primary key is `(user_id, session_id)`. Summary, facts and cursor
are updated with one version-checked statement. `summary_staging_json` stores
bounded partial progress for a single long message; it is never served as the
committed summary. Original messages and their sequences are not rewritten.

Deploy the migration before the new application version (including when leaving
the feature disabled, since session deletion cleans memory). Run from the module:

```powershell
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic current
```

The existing base migrations assume the platform already owns `chat_session`.
For a disposable integration database, prepare that table from the platform schema
as well. Do not point automated tests at a business database. `test_memory_migration.py`
checks SQLite upgrade/downgrade/re-upgrade and generates MySQL SQL **offline**;
it does not prove that a migration has run on MySQL. Reviewable offline DDL is in
`sql/20260904_03.mysql.sql`.

Revision `20261220_04` adds `user_memory` and the indexed `chat_message.memory_pending` flag for cross-session preferences. Existing messages are excluded from automatic extraction. The expected head for this release is `20261220_04`.

To disable a feature, set `CONTEXT_MEMORY_ENABLED=false` or `LONG_TERM_MEMORY_ENABLED=false` as appropriate and restart the service. Keep the schema in place to preserve existing records.

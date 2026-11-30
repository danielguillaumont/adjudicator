# ADR 0003: New database baseline and new Docker names

- Status: accepted
- Date: 2026-11-30

## Context

The Continental's Alembic history (nine migrations) describes career tables. Its data was local-only and personal. Daniel's machine still has the old Compose volume holding that data.

## Decision

- Delete the old migrations and start a **new Alembic baseline** in Phase 1. No career data is migrated.
- Use a **new Compose project name** (`adjudicator`) and **new volume names** (`adjudicator_pg` for PostgreSQL, `adjudicator_data` for artifacts and keys), declared with explicit `name:` keys. The old `continental_postgres_data` volume is never referenced, reset or reused.
- PostgreSQL is not published to the host at all; the API and web ports are published on `127.0.0.1` only (`8400` and `3000` by default, both overridable) to avoid clashing with other local services.
- For manual development the default database is SQLite at `data/adjudicator.sqlite3`; PostgreSQL is used by Compose and tested in CI. Migrations use Alembic batch mode so they run on both.

## Consequences

- Upgrading from v0.3.0 is not supported; v0.3.0 users keep their data in the old volume.
- Every migration is tested up and down on both SQLite and PostgreSQL.

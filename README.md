# ds-project-4

DS Project 4 - Public repository with tracked engineering issues.

## Schema Migrations

`migrations.py` applies versioned SQLite migrations idempotently and verifies SHA-256 checksums against `schema_migrations`.

## Rollback / Forward-Fix Policy

- Never edit an already-applied migration; checksum verification will fail loudly.
- Prefer forward-fix migrations for destructive changes in production.

## Run Tests

```bash
python -m unittest -v
```

-- Runs once, when the auditflow-dev database volume is first initialised (docker-entrypoint-initdb.d).
-- The app migrations need pgvector (backend/alembic/versions/*_search_tables.py, docs/db-schema.md §4).
CREATE EXTENSION IF NOT EXISTS vector;

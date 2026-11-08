# Windows development environment — 2026-11-08

Repository HEAD: feb33fae80fa13f9eb355e8b77d11d0a29c66ab4.
Tracked source files unchanged; no commit, push or PR.

## Database

- Existing infra/docker-compose.yml used, db service only.
- Container auditflow-dev-db-1: healthy, 127.0.0.1:55440 -> 5432.
- Persistent volume auditflow-dev_pgdata. No pre-existing containers/volumes
  were listed before setup; nothing was removed or reset.
- PostgreSQL 16.15, pgvector 0.8.7.
- Image digest: pgvector/pgvector@sha256:0dd3149a06e4579a0d70d8fef9945636cd514005e7237deb27f9b67886f8dc4f.
- Host Python/SQLAlchemy connections verified. See db-status.json.
- All three DBs use current repository Alembic head 4b1e0c7a9d21.
  The old STEP 1 README head d61b69ce8029 is historical.
- auditflow_dev: 0 documents, 0 chunks.
- auditflow_rag_structure and auditflow_rag_fixed: 109 documents each,
  0 chunks each; all 109 DB PDF hashes agree with local files.
- Existing prepare and seed_documents commands reused; no schema edits.
- Backend/frontend containers were not built or started.

## Python and input verification

- Existing .venv, Python 3.12.10.
- Installed ai/requirements-rag.txt (includes AI and backend requirements).
- pip check: No broken requirements found.
- Imports of torch, sentence_transformers, pymupdf, sqlalchemy, alembic,
  psycopg and fastapi passed. No model was instantiated.
- torch 2.11.0+cpu; CUDA unavailable in this installed build.
- sentence-transformers 5.7.0; transformers 5.22.2. Historical transformers
  was 5.22.1; exact historical package reproduction is not claimed.
- Exact package snapshot: installed-packages.txt.
- 109 PDFs found. Full per-file SHA-256 manifest: data-hashes.json.
- Gold workbook SHA-256:
  4561f26313823fdf82bd08ec8b53ff17d96ba2825a10ee21e327d9b4997f1e42.
- Gold loader: dev 30, holdout 18; loaded dev 30, holdout 0.
- Verification command:
  `.venv/Scripts/python.exe -m pytest ai/tests/test_pdf_parser.py ai/tests/test_dummy_pdfs.py ai/tests/test_chunker.py ai/tests/test_chunker_dummy.py ai/tests/test_rag_metrics.py -q -p no:cacheprovider`
- Result: 68 passed in 19.03s. These are parser/chunker/metrics unit tests,
  not a Baseline retrieval evaluation. No destructive DB tests were run.

## Local files and pending work

Generated ignored files: infra/.env, .env.rag-local and storage/setup/*.
Existing root .env was preserved. Backend session.database_url() reads the
process DATABASE_URL and does not automatically load .env. For a host backend
run, construct DATABASE_URL from infra/.env with host 127.0.0.1 and port 55440;
do not copy the Compose-internal hostname db into host connection settings.
Compose supplies DATABASE_URL automatically when starting its backend service.
No OpenAI key is required for the offline Baseline.

Model revision: 5617a9f61b028005a4858fdac845db406aefb181.
No repository hf_cache exists. Model download, GPU setup, model memory checks,
full embedding generation, indexing validation and Baseline evaluation remain
for a separately approved stage. Follow NEXT-STEPS.md for settings and commands.
DBeaver was not installed; it is optional for this environment.

Initial sandbox access to Docker and package downloads was denied; installation
continued successfully using approved elevated tool calls. No unresolved setup
error remains. GPU inference and application HTTP startup are not validated.

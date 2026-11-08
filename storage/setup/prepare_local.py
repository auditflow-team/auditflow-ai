"""One-time setup of this PC's newly created databases; never resets data."""
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'ai'), str(ROOT / 'backend')]
os.environ['PYTHONUTF8'] = '1'
os.environ['PYTHONIOENCODING'] = 'utf-8'

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url
from alembic.config import Config
from alembic import command
from alembic.script import ScriptDirectory
from rag_step1.__main__ import load_environment
from rag_step1.local_db import prepare

load_environment(ROOT / 'infra/.env')
base = URL.create('postgresql+psycopg', username=os.environ['POSTGRES_USER'],
                  password=os.environ['POSTGRES_PASSWORD'], host='127.0.0.1',
                  port=int(os.environ['POSTGRES_PORT']), database=os.environ['POSTGRES_DB'])
os.chdir(ROOT / 'backend')
os.environ['DATABASE_URL'] = base.render_as_string(hide_password=False)
cfg = Config()
cfg.set_main_option('script_location', str(ROOT / 'backend/alembic'))
command.upgrade(cfg, 'head')
heads = ScriptDirectory.from_config(cfg).get_heads()
os.chdir(ROOT)
load_environment(ROOT / '.env.rag-local')
metadata = next((ROOT / 'backend/dummy_data').glob('*.xlsx'))
for experiment in ('structure', 'fixed'):
    prepare(os.environ[f'RAG_{experiment.upper()}_DATABASE_URL'], experiment,
            metadata, ROOT / 'backend/dummy_data')

summary = {'alembic_heads': heads, 'databases': []}
for url in [base] + [make_url(os.environ[f'RAG_{e.upper()}_DATABASE_URL']) for e in ('structure','fixed')]:
    engine = create_engine(url, hide_parameters=True)
    with engine.connect() as c:
        row = {'database': c.execute(text('SELECT current_database()')).scalar_one(),
               'migration': c.execute(text('SELECT version_num FROM alembic_version')).scalar_one(),
               'vector_version': c.execute(text("SELECT extversion FROM pg_extension WHERE extname='vector'")).scalar_one(),
               'documents': c.execute(text('SELECT count(*) FROM documents')).scalar_one(),
               'chunks': c.execute(text('SELECT count(*) FROM document_chunks')).scalar_one()}
        if row['documents']:
            import hashlib
            docs = c.execute(text('SELECT file_name, sha256 FROM documents')).all()
            row['pdf_hash_mismatches'] = sum(hashlib.sha256((ROOT/'backend/dummy_data'/name).read_bytes()).hexdigest() != sha for name,sha in docs)
        summary['databases'].append(row)
    engine.dispose()
(ROOT / 'storage/setup/db-status.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
print(json.dumps(summary, indent=2))

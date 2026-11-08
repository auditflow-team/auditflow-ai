# AuditFlow AI local Baseline procedure

These commands are for the next stage, after approval. No model download,
embedding generation or evaluation was performed during environment setup.
Run PowerShell from the repository root and use the existing .venv.

## Start the database

```powershell
docker compose -f infra/docker-compose.yml --env-file infra/.env up -d --wait db
$env:PYTHONPATH = 'ai;backend'
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$gold = (Get-ChildItem backend/dummy_data -Filter *.xlsx).FullName
```

Credentials are in ignored infra/.env and .env.rag-local. Do not print these
files or run `docker compose config` without redaction. No OpenAI key is needed
for the existing offline Baseline.

## Before downloading or indexing

- Use BAAI/bge-m3 revision 5617a9f61b028005a4858fdac845db406aefb181.
- Check storage/setup/data-hashes.json against the actual input files.
- Decide CPU versus CUDA before indexing. The historical run used CUDA,
  torch 2.11.0+cu128, transformers 5.22.1, sentence-transformers 5.7.0.
- Current dependency installation follows ai/requirements-rag.txt. Its ranges
  do not guarantee historical package versions. See installed-packages.txt.
- Model tags include device, batch size and library versions. STEP 2 must use
  matching settings; do not force the old a294c9f1611c0820 tag onto new vectors.
- RTX 2050 4GB has not been validated here. Do a small memory check after
  approval; reducing batch size changes the model tag. STEP 2 defaults to
  batch 8 and has no batch-size CLI option. Do not silently mix these settings.
- Model loading itself runs a probe and may download weights. It was deferred.

## Index and validate (approval required)

Choose the same device for both stages. Example below uses CPU; this is an
independent reproduction, not a claim of identical GPU timing or model tag.
Allow network access for the first approved model download; use offline mode
only once the selected revision is completely cached in hf_cache.

```powershell
$device = 'cpu'
foreach ($experiment in @('structure','fixed')) {
  $urlEnv = 'RAG_' + $experiment.ToUpper() + '_DATABASE_URL'
  .\.venv\Scripts\python.exe -m rag_step1 --env-file .env.rag-local index --experiment $experiment --url-env $urlEnv --revision 5617a9f61b028005a4858fdac845db406aefb181 --device $device --cache hf_cache --report "storage/rag/$experiment-first.json"
  if ($LASTEXITCODE -ne 0) { throw 'Index failed; inspect the report before continuing' }
  .\.venv\Scripts\python.exe -m rag_step1 --env-file .env.rag-local validate --experiment $experiment --url-env $urlEnv --index-report "storage/rag/$experiment-first.json"
  if ($LASTEXITCODE -ne 0) { throw 'Validation failed' }
}
```

Structure: structure-v1-800, max 800 non-whitespace characters, structure/table
boundaries preserved. Fixed: fixed-v1-500, 500 characters including whitespace,
no overlap. Existing parser and Chunk.index_text only; no contextual enrichment.
Dense embeddings: float32, 1024 dimensions, L2 normalization, max_tokens=8192,
default batch=8. Historical expected counts: 1393 / 1331 chunks, 109 documents
and 451 pages; verify actual results rather than assuming them.

## Evaluate the existing Baseline (approval required)

```powershell
$env:HF_HUB_OFFLINE = '1'
.\.venv\Scripts\python.exe -m rag_step2 --env-file .env.rag-local --gold $gold --revision 5617a9f61b028005a4858fdac845db406aefb181 --device $device --cache hf_cache --out storage/rag/step2
```

Existing STEP 2 compares BM25, Dense, chunk RRF hybrid and document RRF
hybrid_doc. Candidate depths 20/50/100; default 50, RRF k=60; document Top 5.
BM25 k1=1.2, b=0.75; id-prefix+hangul-bigram-v1 tokenizer. E1 Scope OFF;
E2 Scope OFF/ON. Scope uses product/lot/change only and is not ACL.
Metrics: document Recall@5, MRR@5, nDCG@5. Load/evaluate dev 30 only;
holdout 18 remains excluded. Do not execute rag_e3/rag_e4, reranking,
contextual enrichment or other advanced experiments as part of this Baseline.

For supplied document ranking JSON only, the existing metrics CLI is:

```powershell
.\.venv\Scripts\python.exe -m rag_step1 evaluate-dev --gold $gold --predictions storage/dev-predictions.json --report storage/dev-metrics.json
```

Do not run destructive DB tests, reset databases, or use `down -v`.
DBeaver is optional; use host 127.0.0.1, port 55440, and credentials from the
local environment file if installing it separately later.

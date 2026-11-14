# FastAPI backend image for the local Compose stack (infra/docker-compose.yml). Build context: repository root.
# Used by both the one-shot `migrate` service (alembic upgrade head) and the `backend` service (uvicorn).
#
# Search runtime (backend/app/search/runtime.py, PR #83): the image also carries the ai/ packages it imports
# (rag_service, rag_step1, rag_step2, pdf_parser, ...) at /app/ai — the path backend/app/search/__init__.py adds to
# sys.path — and the pinned CPU packages of infra/requirements-search.txt. Model weights are NOT in the image:
# docker-compose.yml mounts a Hugging Face cache read-only (HF_HUB_CACHE, offline). The search router is still not
# registered in app.main, so this does not expose /api/v1/search by itself.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app/backend

COPY backend/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt

# CPU-only PyTorch first, from the PyTorch CPU index (2.11.0 -> 2.11.0+cpu, as in the PR #73 CPU checks).
# Installing it before sentence-transformers keeps pip from resolving a CUDA build from PyPI.
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch==2.11.0
COPY infra/requirements-search.txt /tmp/requirements-search.txt
RUN pip install -r /tmp/requirements-search.txt && rm /tmp/requirements-search.txt

COPY ai/ /app/ai/
COPY backend/ ./

# 담당자 PDF 업로드 저장 위치 (DOCUMENT_STORAGE_PATH/uploads). Compose가 이름 있는 볼륨을 붙이며, 빈 볼륨은 이 폴더의 소유자(app)를 물려받음
RUN mkdir -p /app/backend/dummy_data/uploads
RUN useradd --create-home --uid 10001 app && chown -R app /app
USER app

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

# FastAPI backend image for the local Compose stack (infra/docker-compose.yml). Build context: repository root.
# Used by both the one-shot `migrate` service (alembic upgrade head) and the `backend` service (uvicorn).
# ai/ is not copied: the search router is not registered yet and the PDF parser link (PARSED_PAGES_DIR)
# is off by default. The ML runtime for search is pending ADR-010.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app/backend

COPY backend/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt

COPY backend/ ./

RUN useradd --create-home --uid 10001 app && chown -R app /app
USER app

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

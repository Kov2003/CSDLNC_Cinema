FROM python:3.12.16-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY scripts/requirements-db.txt scripts/
COPY backend/requirements.txt backend/
RUN python -m pip install --disable-pip-version-check --no-cache-dir -r backend/requirements.txt

COPY backend/*.py backend/
COPY scripts/db.py scripts/
COPY infra/redis/*.lua infra/redis/

USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_ROOT_USER_ACTION=ignore \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .
COPY service ./service

# Sin privilegios de root
RUN useradd --system --uid 10001 --no-create-home teselia
USER teselia

EXPOSE 8100
# API: RAG_WORKERS procesos de gunicorn (cada uno con su pool de conexiones). El worker de ingesta usa la misma imagen
# (python -m service.worker)
CMD ["sh", "-c", "exec gunicorn app:app --bind 0.0.0.0:8100 --workers ${RAG_WORKERS:-2} --worker-class uvicorn_worker.UvicornWorker --timeout 300 --graceful-timeout 30 --keep-alive 10 --access-logfile - --log-level ${LOG_LEVEL:-info}"]

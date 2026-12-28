FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_ROOT_USER_ACTION=ignore \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# OCR con Tesseract (español, portugués, inglés) y .doc con antiword
RUN apt-get update && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-spa tesseract-ocr-por tesseract-ocr-eng \
        antiword \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .
COPY service ./service

# Sin privilegios de root
RUN useradd --system --uid 10001 --no-create-home teselia
USER teselia

EXPOSE 8030
# Un solo proceso uvicorn: cada lectura corre en un proceso propio (service/api.py)
CMD ["sh", "-c", "exec uvicorn app:app --host 0.0.0.0 --port 8030 --log-level ${LOG_LEVEL:-info}"]

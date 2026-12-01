FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# poppler-utils gives a second opinion on broken PDFs; tesseract enables the OCR
# fallback for pages without a text layer (the skill reports the page instead if
# tesseract is absent).
RUN apt-get update && apt-get install -y --no-install-recommends \
        poppler-utils tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# The evaluator installs the skill at /skills/weekly-skill; keep that layout.
COPY . /skills/weekly-skill
RUN chmod +x /skills/weekly-skill/scripts/parse.py || true

WORKDIR /app
CMD ["python3", "/skills/weekly-skill/scripts/parse.py", "doctor"]

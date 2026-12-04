FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data \
    TZ=America/Toronto

RUN apt-get update && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app/ .

RUN useradd --uid 1000 --create-home appuser && mkdir -p /data && chown appuser /data
USER appuser

EXPOSE 8000
VOLUME ["/data"]
HEALTHCHECK --interval=60s --timeout=5s --retries=3 \
  CMD python -c "import os,ssl,urllib.request as u;s='https' if os.getenv('HTTPS','').lower() in ('1','true','yes','on') else 'http';u.urlopen(s+'://127.0.0.1:8000/healthz',context=ssl._create_unverified_context())" || exit 1
CMD ["python", "start.py"]

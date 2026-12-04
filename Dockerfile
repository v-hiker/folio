FROM python:3.12-slim

ARG PIP_INDEX_URL=""

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=UTC \
    FOLIO_PORT=9096 \
    FOLIO_MEDIA_ROOT=/media \
    FOLIO_DATA_DIR=/data

LABEL org.opencontainers.image.title="Folio" \
      org.opencontainers.image.description="Self-hosted NAS photo and video gallery with native folder tree, Live Photo/HEIC, GPS map, local ONNX AI search and face clustering" \
      org.opencontainers.image.licenses="MIT"

WORKDIR /app
COPY requirements.txt /app/requirements.txt

RUN apt-get update && \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ffmpeg tzdata && \
    rm -rf /var/lib/apt/lists/* && \
    if [ -n "$PIP_INDEX_URL" ]; then \
      pip install --no-cache-dir -i "$PIP_INDEX_URL" -r /app/requirements.txt; \
    else \
      pip install --no-cache-dir -r /app/requirements.txt; \
    fi

COPY app /app/app

EXPOSE 9096

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:9096/api/health', timeout=3)"

CMD ["python", "-m", "app.server"]

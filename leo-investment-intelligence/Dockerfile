# Single image for the LII API and the independent IR controller.
# The API runs by default; the controller runs with `python -m lii_controller` (see docker-compose.yml / Helm).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/backend:/app/ir-controller \
    LII_DB_PATH=/var/lib/lii/lii.db \
    LII_VDR_DIR=/var/lib/lii/vdr \
    LII_WAZUH_LOG_PATH=/var/log/lii/lii-security.json

RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin lii \
    && mkdir -p /var/lib/lii /var/log/lii \
    && chown lii:lii /var/lib/lii /var/log/lii

WORKDIR /app
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install -r /app/backend/requirements.txt

COPY backend/lii /app/backend/lii
COPY backend/data /app/backend/data
COPY ir-controller/lii_controller /app/ir-controller/lii_controller

USER 10001:10001
EXPOSE 8000
VOLUME ["/var/lib/lii", "/var/log/lii"]

HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2).status == 200 else 1)"

CMD ["uvicorn", "--factory", "lii.main:create_app", "--host", "0.0.0.0", "--port", "8000"]

# =============================================================
# Dockerfile para el pipeline ETL y el dashboard Streamlit
# =============================================================
# Una sola imagen sirve para:
#   - etl_worker   (command override: supercronic con config/crontab)
#   - etl_pipeline (CMD por defecto = ETL)
#   - dashboard   (command override en docker-compose)
#
# Dependencias: solo pyproject.toml (PEP 621). No hay requirements.txt.
# =============================================================

# --- Etapa 1: Builder ---
FROM python:3.11-slim AS builder

WORKDIR /build

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Sólo pyproject.toml: esta capa (dependencias de terceros) se reutiliza
# mientras no cambien las dependencias. Antes se copiaba también el
# código, y cualquier cambio en etl/ o dashboard/ volvía a descargar y
# compilar pandas, pyarrow, streamlit, etc. Los paquetes vacíos alcanzan
# para resolver dependencias; el código real se instala en la etapa 2.
COPY pyproject.toml ./
RUN : > README.md \
    && mkdir -p etl dashboard \
    && touch etl/__init__.py dashboard/__init__.py \
    && pip wheel --no-cache-dir --wheel-dir /build/wheels ".[dashboard]"

# --- Etapa 2: Runtime ---
FROM python:3.11-slim

# Etiqueta para limpiar sólo las imágenes viejas de este proyecto
# (docker image prune --filter label=project=etl-biomasa).
LABEL project=etl-biomasa

WORKDIR /app

# libexpat1: la necesita GDAL dentro de las ruedas de rasterio (mapa de INTA en
# el dashboard y scripts/mnc_preparar.py); python:3.11-slim no la trae.
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1     && rm -rf /var/lib/apt/lists/*

RUN useradd -m -u 1000 appuser \
    && mkdir -p /app/data /app/logs \
    && chown -R appuser:appuser /app

COPY --from=builder /build/wheels /wheels
RUN pip install --no-cache /wheels/*

# supercronic: cron para contenedores. Corre como proceso principal de
# etl_worker y pasa la salida del ETL (JSON, una línea por evento) tal cual
# a "docker logs", en el momento. Reemplaza a Ofelia: ya no hace falta un
# contenedor aparte con el socket de Docker montado.
# Versión fija y SHA1 publicados en
# https://github.com/aptible/supercronic/releases/tag/v0.2.51
ARG TARGETARCH=amd64
ARG SUPERCRONIC_VERSION=v0.2.51
RUN set -eu; \
    case "${TARGETARCH}" in \
      amd64) sha1=1692066e350a88ff4d7d6474fe3c7a6c41ec5e89 ;; \
      arm64) sha1=9d4c2000493215a1898502b2fc2dada3e8ea8c7a ;; \
      *) echo "arquitectura sin supercronic: ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    url="https://github.com/aptible/supercronic/releases/download/${SUPERCRONIC_VERSION}/supercronic-linux-${TARGETARCH}"; \
    python -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], '/usr/local/bin/supercronic')" "$url"; \
    echo "${sha1}  /usr/local/bin/supercronic" | sha1sum -c -; \
    chmod 0755 /usr/local/bin/supercronic

# Código del proyecto (paquete etl + dashboard)
COPY --chown=appuser:appuser . .

# Reinstalar el paquete con el código real (en /wheels quedó el de
# paquetes vacíos), sin dependencias: ya están instaladas.
USER root
RUN pip install --no-cache-dir --no-deps --force-reinstall .
USER appuser

ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1

CMD ["python", "-m", "etl.pipelines.run_etl", "--config", "config/paths.yaml"]

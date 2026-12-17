# The vessel: the daemon's backend (FastAPI), with the Babelr client it talks through.
FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
        curl git build-essential ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Hands in GIMP (Apelles, the easel), only for a member whose member.env says WITH_APELLES=1:
# GIMP 3 with its Python, and Apelles in its own virtualenv. The vessel runs it with the
# system python3 first on PATH, since GIMP's Python-Fu needs the one GIMP was built with.
ARG WITH_APELLES=0
ARG APELLES_REF=main
RUN if [ "$WITH_APELLES" = "1" ]; then \
        apt-get update && apt-get install -y --no-install-recommends gimp python3-gi gir1.2-gimp-3.0 \
        && rm -rf /var/lib/apt/lists/* \
        && python -m venv /opt/apelles \
        && /opt/apelles/bin/pip install --no-cache-dir "git+https://github.com/KohlJary/apelles@${APELLES_REF}"; \
    fi

WORKDIR /app
COPY src/vessel/backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY src/babelr/packages/agent-client-py /opt/babelr-agent
RUN pip install --no-cache-dir /opt/babelr-agent

COPY src/vessel/backend backend
COPY seed/vessel_seed.py seed/member_genesis.py seed/member_name.py seed/genesis_import.py /house/

WORKDIR /app/backend
ENV PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["python", "main_sdk.py"]

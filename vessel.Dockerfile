# The vessel: the daemon's backend (FastAPI), with the Babelr client it talks through.
FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
        curl git build-essential ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Hands in GIMP (Apelles, art_study/apelles_hands.py), only for a member whose member.env says
# WITH_APELLES=1: GIMP 3 with its Python. Apelles itself comes from the house's read-only clone
# (APELLES_HOME=/house-repos/apelles). GIMP's Python-Fu runs the first python3 on PATH, and here
# that's the vessel's /usr/local/bin/python3 (no gi), which fails every painting ("Stopping at
# failing batch command"). So Apelles runs GIMP through a wrapper with the system Python first.
ARG WITH_APELLES=0
RUN if [ "$WITH_APELLES" = "1" ]; then \
        apt-get update && apt-get install -y --no-install-recommends gimp python3-gi gir1.2-gimp-3.0 \
        && rm -rf /var/lib/apt/lists/* \
        && printf '#!/bin/sh\nexec env -u VIRTUAL_ENV -u PYTHONPATH -u PYTHONHOME PATH="/usr/bin:/bin:$PATH" gimp-console-3.0 "$@"\n' \
            > /usr/local/bin/apelles-gimp \
        && chmod +x /usr/local/bin/apelles-gimp; \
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

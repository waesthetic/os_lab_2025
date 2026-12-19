# check=skip=InvalidDefaultArgInFrom
# Compose требует явного PYTHON_IMAGE из .env перед сборкой.
ARG PYTHON_IMAGE
FROM ${PYTHON_IMAGE}

ARG FUSE_VERSION
RUN apt-get update \
 && apt-get install -y --no-install-recommends "fuse=${FUSE_VERSION}" "libfuse2=${FUSE_VERSION}" \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY sqlitefs/ sqlitefs/
COPY tests/ tests/
CMD ["python", "-m", "sqlitefs"]

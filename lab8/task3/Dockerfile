ARG PYTHON_IMAGE
FROM ${PYTHON_IMAGE}

ARG S3FS_VERSION
ARG FUSE_VERSION
RUN apt-get update && apt-get install -y --no-install-recommends \
    s3fs=${S3FS_VERSION} fuse=${FUSE_VERSION} ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
ENV PYTHONPATH=/app PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY hybrid hybrid
COPY tests tests
CMD ["python", "-m", "hybrid.worker"]

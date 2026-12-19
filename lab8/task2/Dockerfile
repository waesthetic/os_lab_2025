ARG T2_GO_IMAGE
ARG T2_PYTHON_IMAGE
FROM ${T2_GO_IMAGE} AS builder
ARG T2_GOOFYS_VERSION
RUN --mount=type=cache,target=/go/pkg/mod \
    CGO_ENABLED=0 go install -ldflags="-X main.Version=${T2_GOOFYS_VERSION##*-}" github.com/kahing/goofys@${T2_GOOFYS_VERSION}

FROM ${T2_PYTHON_IMAGE}
ARG T2_S3FS_VERSION
RUN apt-get update && apt-get install -y --no-install-recommends \
    fuse s3fs=${T2_S3FS_VERSION} && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip pip install -r requirements.txt
COPY --from=builder /go/bin/goofys /usr/local/bin/
COPY benchmark/ benchmark/
COPY tests/ tests/
COPY .env.example .
ENTRYPOINT ["python", "-u", "-m", "benchmark.runtime"]

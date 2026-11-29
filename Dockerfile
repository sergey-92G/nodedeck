FROM node:22-bookworm-slim@sha256:e9f565d32859f0cbfb52125eafe8be39390f24dac302dc3cdf566e8ba3ab21ee AS ui
WORKDIR /ui-prototype
COPY ui-prototype/package*.json ./
ARG TARGETARCH
ARG NPM_LOCK_HASH=local
RUN --mount=type=cache,id=netdash-linux-${TARGETARCH}-node22-${NPM_LOCK_HASH},target=/root/.npm,sharing=locked npm ci
COPY ui-prototype/ ./
COPY chrome-extension/ /chrome-extension/
COPY tests/*.mjs /tests/
RUN node --test /tests/*.mjs
RUN npm run build

FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b AS runtime

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    tzdata iputils-ping iproute2 net-tools curl arp-scan nmap samba-common-bin openssh-client sshpass \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements-linux.lock ./
ARG TARGETARCH
ARG PIP_LOCK_HASH=local
RUN --mount=type=cache,id=netdash-linux-${TARGETARCH}-python312-${PIP_LOCK_HASH},target=/root/.cache/pip,sharing=locked \
    pip install -r requirements-linux.lock -r requirements.txt

ARG SOURCE_COMMIT
LABEL org.opencontainers.image.revision=$SOURCE_COMMIT
ARG NETDASH_BUILD_DATE=""
ENV NETDASH_BUILD_DATE=${NETDASH_BUILD_DATE}

COPY app ./app
COPY chrome-extension ./chrome-extension
COPY --from=ui /ui-prototype/dist ./ui-prototype/dist
COPY LICENSE NOTICE ./
COPY licenses ./licenses
COPY scripts/cleanup_demo_data.py scripts/seed_demo_data.py ./scripts/
COPY scripts/container-health.py ./scripts/container-health.py
COPY run.py .
COPY entrypoint.sh /entrypoint.sh
RUN sed -i 's/\r$//' /entrypoint.sh && chmod +x /entrypoint.sh

RUN mkdir -p /data /config

ENV NETDASH_DATA_DIR=/data
EXPOSE 18787

HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
  CMD ["python", "scripts/container-health.py"]

ENTRYPOINT ["/entrypoint.sh"]

FROM runtime AS checks
COPY requirements-check.txt requirements-check-linux.lock ./
ARG PIP_CHECK_LOCK_HASH=local
RUN --mount=type=cache,id=netdash-linux-${TARGETARCH}-python312-checks-${PIP_CHECK_LOCK_HASH},target=/root/.cache/pip,sharing=locked pip install -r requirements-check-linux.lock -r requirements-check.txt
COPY tests ./tests
COPY scripts ./scripts
COPY pyproject.toml .
ENTRYPOINT ["python", "scripts/check.py"]

FROM runtime AS release

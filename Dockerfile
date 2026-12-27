# syntax=docker/dockerfile:1
# The base images are fixed to a Python and a Node version on Debian trixie: a rebuild with --pull picks up their security fixes, and
# Dependabot suggests the next ones.

# 1. The page: web/index.html, minified
FROM node:26-trixie-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
# no install scripts: nothing here needs one, and they are the usual way in for a hijacked package
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY web/build.mjs web/index.html ./
RUN npm run build

# 2. The Python packages: exactly the locked ones, and only ready-made ones, so nothing is built or run while installing
FROM python:3.13-slim-trixie AS packages
WORKDIR /build
COPY requirements.txt .
RUN python -m venv --without-pip /venv \
    && python -m pip --python /venv/bin/python install --no-cache-dir --only-binary :all: --require-hashes -r requirements.txt

# 3. What runs: no Node, no pip, no root
FROM python:3.13-slim-trixie
LABEL org.opencontainers.image.title="Denon AVR web remote" \
      org.opencontainers.image.description="Self-hosted web remote for the Denon AVR-S660H receiver" \
      org.opencontainers.image.source="https://github.com/TRENX-TB/Denon-AVR-Web-App" \
      org.opencontainers.image.licenses="MIT" \
      net.unraid.docker.webui="http://[IP]:[PORT:24660]/" \
      net.unraid.docker.icon="https://raw.githubusercontent.com/TRENX-TB/Denon-AVR-Web-App/main/docs/icon.png"
ENV PATH="/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    CONFIG_DIR=/config
# 99:100 is "nobody:users", the owner of app data on Unraid. upgrade: Debian's security fixes that are newer than the base image
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip uninstall -y --quiet --root-user-action=ignore pip \
    && mkdir /config \
    && chown 99:100 /config
WORKDIR /app
COPY --from=packages /venv /venv
COPY LICENSE THIRD_PARTY.md ./
COPY app/ ./
COPY --from=web /web/dist/index.html ./
USER 99:100
VOLUME ["/config"]
EXPOSE 24660
HEALTHCHECK --interval=30s --timeout=8s --start-period=15s --retries=3 CMD ["python", "listen.py"]
CMD ["python", "main.py"]

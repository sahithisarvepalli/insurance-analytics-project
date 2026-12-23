# syntax=docker/dockerfile:1
FROM mcr.microsoft.com/devcontainers/python:3.11

RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client \
    && rm -rf /var/lib/apt/lists/*

# Install Python packages here, not in setup.sh, so Docker caches this layer.
# A rebuild only reinstalls them when one of these files changes, and the pip
# cache mount keeps downloaded wheels between those rebuilds.
COPY requirements.txt requirements-dev.txt requirements-dashboard.txt \
    requirements-lock.txt /tmp/pip/
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --upgrade pip setuptools wheel \
    && pip install \
        -c /tmp/pip/requirements-lock.txt \
        -r /tmp/pip/requirements.txt \
        -r /tmp/pip/requirements-dev.txt \
        -r /tmp/pip/requirements-dashboard.txt

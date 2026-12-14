# syntax=docker/dockerfile:1
#
# Law MCP server s embedding modelem; databáze žije ve volume /data.
#
#   docker build -t legal-mcp:cpu .                                  # server a měsíční aktualizace
#   docker build --build-arg TORCH_VARIANT=cuda -t legal-mcp:cuda .  # prvotní indexování na GPU
#
# Varianta vybírá torch (extra `cpu` z indexu PyTorch bez knihoven CUDA, nebo `cuda` z PyPI).
# Model (BAAI/bge-m3 ve změřené revizi) je v image, server ho čte bez sítě.

ARG PYTHON_IMAGE=python:3.14-slim-trixie

FROM ${PYTHON_IMAGE} AS build
ARG TORCH_VARIANT=cpu
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    uv sync --locked --no-dev --no-install-project \
        --extra sentence-transformers --extra "${TORCH_VARIANT}"
COPY aliases.toml eurlex_acts.toml ./
COPY corrections/ corrections/
COPY src/ src/

FROM build AS model
# Revize bge-m3 nese váhy jen jako pytorch_model.bin a model se z nich načte. Transformers by
# po načtení stáhl ještě převedenou kopii (model.safetensors z PR větve hubu, další 2,2 GB),
# kterou se změřenou revizí server nepoužije.
ENV SENTENCE_TRANSFORMERS_HOME=/opt/models \
    HF_HOME=/opt/models/huggingface \
    DISABLE_SAFETENSORS_CONVERSION=1
RUN /app/.venv/bin/python src/fetch_model.py

FROM ${PYTHON_IMAGE} AS runtime
RUN useradd --create-home --uid 1000 law \
    && mkdir /data \
    && chown law:law /data
COPY --from=build /app /app
COPY --from=model /opt/models /opt/models
# MALLOC_ARENA_MAX: vlákna LanceDB dostávají od glibc vlastní arény (až 8 na jádro) a uvolněná
# paměť v nich zůstává. Indexer, který zapíše tisíce znění, tak narostl na 19,7 GB;
# s osmi arénami je zápis jen o 13 % pomalejší a paměti zabere zlomek (krok 10.6).
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    SENTENCE_TRANSFORMERS_HOME=/opt/models \
    HF_HOME=/opt/models/huggingface \
    HF_HUB_OFFLINE=1 \
    LAW_DB_PATH=/data/law_db \
    MALLOC_ARENA_MAX=8
WORKDIR /app
USER law
VOLUME /data
EXPOSE 8765
CMD ["python", "src/mcp_law_server.py", "--transport", "streamable-http", "--host", "0.0.0.0", "--port", "8765"]

# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /uvx /usr/local/bin/
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project --no-editable
COPY src/ep_mcp ./src/ep_mcp
COPY xray_archive/ep_survey_contract ./xray_archive/ep_survey_contract
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable

FROM python:3.12-slim-bookworm AS runtime
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates dnsutils \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 epmcp
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    EP_HTTP_BIND_HOST=0.0.0.0 \
    EP_PROVIDER_MODE=offline \
    EP_ARCHIVE_MODE=live \
    EP_HTTP_TRUSTED_PROXY_ORIGINS=https://159.226.170.75:30765,https://159.226.170.75
USER epmcp
EXPOSE 8765
ENTRYPOINT ["ep-mcp"]

FROM runtime AS http-test
CMD ["--transport", "streamable-http", "--http-public-archives", "--http-public-test"]

FROM runtime AS production
CMD ["--transport", "streamable-http", "--http-allow-live-ep", "--http-self-service"]

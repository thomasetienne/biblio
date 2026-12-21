FROM ghcr.io/astral-sh/uv:0.11.16 AS uv
FROM python:3.12-slim

COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/opt/biblio HOME=/tmp
WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE THIRD_PARTY_NOTICES.md ./
COPY src ./src
RUN uv sync --locked --extra mcp --no-dev --no-editable

USER 65532:65532
EXPOSE 8080
CMD ["/opt/biblio/bin/python", "-m", "biblio_cli.container", "--transport", "http", "--host", "0.0.0.0"]

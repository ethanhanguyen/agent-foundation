FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

COPY pyproject.toml uv.lock* ./
RUN uv sync --frozen --no-dev

COPY src/ src/
COPY tools/ tools/
COPY mcp/ mcp/
COPY crews/ crews/
COPY flows/ flows/
COPY admin/ admin/

ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8600

# Admin console is the default cloud surface; override with `foundation run-crew ...`
CMD ["foundation", "serve-admin", "--host", "0.0.0.0"]

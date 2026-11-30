# Build stage: install the job and its dependencies into a virtual environment with uv.
FROM python:3.12-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /bin/uv

# Compile bytecode for a faster start, copy files rather than link them because the
# cache is a separate mount, leave out development tools, and use the image's Python.
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_DEV=1 \
    UV_PYTHON_DOWNLOADS=0

WORKDIR /app

# Dependencies first, so this layer is reused until uv.lock or pyproject.toml changes.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-install-project --no-editable

# Then the project itself. --no-editable installs it inside the environment, so the
# final stage needs no source code.
COPY . /app
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-editable


# Final stage: only Python and the finished environment.
FROM python:3.12-slim

# Run as an ordinary user rather than root.
RUN useradd --create-home --uid 10001 archiver

COPY --from=builder /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH"
USER archiver

# `docker run <image>` collects the stats. `docker run <image> migrate` updates the schema.
ENTRYPOINT ["stats-archiver"]
CMD ["run"]

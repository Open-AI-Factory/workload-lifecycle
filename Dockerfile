FROM python:3.13-slim-trixie

ARG APP_HOME=/app
WORKDIR ${APP_HOME}

COPY app ./app
COPY main.py pyproject.toml uv.lock ./

# uv sync
RUN pip install --no-cache-dir uv \
    && uv sync --frozen --no-dev

CMD ["uv", "run", "main.py"]

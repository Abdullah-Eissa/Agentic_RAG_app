FROM ghcr.io/astral-sh/uv:python3.12-bookworm

WORKDIR /app

# Install additional system dependencies for lxml and other packages
RUN apt-get update && apt-get install -y \
    build-essential \
    libavif-dev pkg-config \
    libjpeg-dev \
    gcc unzip zip \
    python3-dev \
    libxml2-dev \
    libxslt1-dev \
    libffi-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY src/requirements.txt .

RUN UV_HTTP_TIMEOUT=300 uv pip install -r requirements.txt --system

COPY src/ .

RUN mkdir -p models/db_schemes/minirag

COPY docker/minirag/alembic.ini /app/models/db_schemes/minirag/alembic.ini

COPY docker/minirag/entrypoint.sh /entrypoint.sh

RUN chmod +x /entrypoint.sh

# ENTRYPOINT ["/bin/sh", "/entrypoint.sh"]

CMD [ "python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "5000", "--workers", "4"]
#python -m uvicorn main:app --reload --host 0.0.0.0 --port 5000

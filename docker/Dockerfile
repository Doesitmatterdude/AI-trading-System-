FROM python:3.12-slim

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Create app directory
WORKDIR /app

# Copy project files
COPY pyproject.toml .
COPY alembic.ini .
COPY src/ src/

# Install the package
RUN pip install --upgrade pip && \
    pip install -e .

# Writable location for detector checkpoints; bind a volume here in compose so
# state survives a container restart.
RUN mkdir -p /app/var/hermes

# Default entrypoint. The `migrate` compose service overrides it with alembic.
ENTRYPOINT ["python", "-m", "hermes"]

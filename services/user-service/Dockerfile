FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Build deps for cryptography / argon2-cffi if wheels aren't available.
RUN apt-get update \
  && apt-get install -y --no-install-recommends build-essential libffi-dev \
  && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install the workspace shared lib first (separate layer for cache hits on
# service code changes).
COPY platform_common /app/platform_common
RUN pip install -e /app/platform_common

# Then the service itself.
COPY services/user-service /app/services/user-service
RUN pip install -e /app/services/user-service

# Drop privileges.
RUN useradd --create-home --uid 10001 svcuser \
  && chown -R svcuser:svcuser /app
USER svcuser

EXPOSE 8001

CMD ["uvicorn", "user_service.main:app", "--host", "0.0.0.0", "--port", "8001"]

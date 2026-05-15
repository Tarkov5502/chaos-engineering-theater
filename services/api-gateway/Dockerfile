FROM python:3.14-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
  && apt-get install -y --no-install-recommends build-essential libffi-dev \
  && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY platform_common /app/platform_common
RUN pip install -e /app/platform_common

COPY services/api-gateway /app/services/api-gateway
RUN pip install -e /app/services/api-gateway

RUN useradd --create-home --uid 10001 svcuser \
  && chown -R svcuser:svcuser /app
USER svcuser

EXPOSE 8000

CMD ["uvicorn", "api_gateway.main:app", "--host", "0.0.0.0", "--port", "8000"]

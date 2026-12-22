# Production multi-stage image for FastAPI /v1/ gateway & cloud-api services
FROM python:3.11-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY packages ./packages
COPY services ./services
COPY infra ./infra
RUN pip install --no-cache-dir --upgrade pip uv \
    && uv sync --frozen --no-dev --all-packages
EXPOSE 8080
CMD ["uv", "run", "uvicorn", "services.gateway.app:app", "--host", "0.0.0.0", "--port", "8080"]

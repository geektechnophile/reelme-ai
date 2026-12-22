# Production multi-stage image for FastAPI /v1/ gateway + wired companion runtime
FROM python:3.11-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY packages ./packages
COPY apps/drone_reel_me ./apps/drone_reel_me
COPY services ./services
COPY infra ./infra
COPY sim/models/x500_360cam ./sim/models/x500_360cam
RUN pip install --no-cache-dir --upgrade pip uv \
    && uv sync --frozen --no-dev --all-packages
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=5s --retries=3 --start-period=10s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/v1/healthz', timeout=3)"
CMD ["uv", "run", "--no-dev", "uvicorn", "services.gateway.main:app", "--host", "0.0.0.0", "--port", "8080"]

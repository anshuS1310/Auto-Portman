FROM python:3.13.5-slim@sha256:4c2cf9917bd1cbacc5e9b07320025bdb7cdf2df7b0ceaccb55e9dd7e30987419 AS app-base
LABEL org.opencontainers.image.title="Auto PortMan" \
      org.opencontainers.image.description="Deterministic portfolio management simulation"
WORKDIR /app
ENV PYTHONHASHSEED=0 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app/src
COPY src/ /app/src/
COPY rules/ /app/rules/
COPY scenarios/ /app/scenarios/
FROM app-base AS test
COPY tests/ /app/tests/

FROM app-base AS runtime
ENTRYPOINT ["python", "-m", "apm.cli"]
CMD ["run"]
